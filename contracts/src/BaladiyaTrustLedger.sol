// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";

/// @title BaladiyaTrustLedger — verifiable municipal budgeting and public-works settlement (Track 4)
/// @notice On-chain mirror of the authorized financial workflow of Baladiya-Trust:
///         FundingRound -> Project (allocation within the round's budget cap) -> Tranche (one per milestone)
///         -> treasury approval -> single release by the settlement agent.
///         Identifiers are the Django UUIDs (Person A's models) encoded as bytes32. Amounts are in millimes
///         (1 TND = 1000). The contract records and enforces settlements; the TND transfer itself is off-chain.
/// @dev    Privacy: only public identifiers, amounts and cryptographic commitments are stored. No names,
///         emails, addresses, identity documents or GPS coordinates ever reach this contract.
///         Reentrancy: the contract makes no external calls and holds no ETH/tokens, so there is no reentrancy
///         surface; every function still follows checks-effects(-interactions) ordering.
contract BaladiyaTrustLedger is AccessControl, Pausable {
    // ------------------------------------------------------------------ roles
    /// @notice Municipal treasury: creates rounds, registers projects/tranches, approves tranches.
    bytes32 public constant TREASURY_ROLE = keccak256("TREASURY_ROLE");
    /// @notice Settlement executor (the backend's AGENT_SERVICE key): can only release an APPROVED tranche, once.
    bytes32 public constant SETTLEMENT_AGENT_ROLE = keccak256("SETTLEMENT_AGENT_ROLE");
    /// @notice Residency authority: issues and revokes soulbound residency credentials.
    bytes32 public constant CREDENTIAL_ISSUER_ROLE = keccak256("CREDENTIAL_ISSUER_ROLE");
    /// @notice Backend relayer that records citizens' participation (citizens have no wallets).
    bytes32 public constant PARTICIPATION_RELAYER_ROLE = keccak256("PARTICIPATION_RELAYER_ROLE");

    // ------------------------------------------------------------------ data model
    struct FundingRound {
        bytes32 municipalityId;
        uint256 budgetCap; // millimes available for project allocations in this round
        uint256 allocated; // sum of registered project allocations
        uint64 startsAt; // participation window (used by voter participation, Phase 3)
        uint64 endsAt;
        bool exists;
        bool closed; // closed rounds accept no new projects
    }

    enum ProjectStatus {
        None,
        Active,
        Suspended,
        Completed
    }

    struct Project {
        bytes32 roundId;
        bytes32 municipalityId;
        uint256 allocation; // approved allocation (millimes)
        uint256 trancheTotal; // sum of registered tranche amounts
        uint256 released; // sum of released tranches
        bytes32 commitment; // commitment to off-chain project data (contractor, documents...)
        ProjectStatus status;
    }

    enum TrancheStatus {
        None,
        Registered,
        Approved,
        Released
    }

    struct Tranche {
        bytes32 projectId;
        bytes32 milestoneId;
        uint256 amount; // planned amount (Django Tranche.amount_tnd)
        uint256 approvedAmount; // amount approved by the treasury (Django Tranche.approved_amount_tnd)
        TrancheStatus status;
        bytes32 settlementId; // keccak256 of Django SettlementRecord.idempotency_key
        bytes32 settlementCommitment; // commitment binding payment to its evidence set
        uint64 approvedAt;
        uint64 releasedAt;
        address releasedBy;
    }

    mapping(bytes32 => FundingRound) private _rounds;
    mapping(bytes32 => Project) private _projects;
    mapping(bytes32 => Tranche) private _tranches;
    /// @notice settlementId -> trancheId (idempotency: one settlement request settles at most one tranche, once)
    mapping(bytes32 => bytes32) public trancheOfSettlement;
    /// @notice settlement commitment -> trancheId (public verification by commitment)
    mapping(bytes32 => bytes32) public trancheOfCommitment;
    uint256 public releasedTrancheCount;

    // ------------------------------------------------------------------ soulbound residency credentials
    /// @dev Mirrors Person A's governance.CredentialStatus (ACTIVE / EXPIRED / REVOKED); None = never issued.
    enum CredentialStatus {
        None,
        Active,
        Expired,
        Revoked
    }

    /// @notice A credential is identified ONLY by its commitment C = H(voterSecret, municipalityId, salt), computed
    ///         off-chain. The chain never learns who the holder is. Residency itself is verified off-chain by the
    ///         issuer (municipal registry); the credential is the issuer's signed-on-chain attestation of that check.
    struct Credential {
        bytes32 municipalityId;
        uint64 issuedAt;
        uint64 expiresAt;
        bool revoked;
    }

    mapping(bytes32 => Credential) private _credentials;
    /// @notice roundId -> nullifier -> used. A nullifier can be used once per round.
    mapping(bytes32 => mapping(bytes32 => bool)) public nullifierUsed;
    /// @notice roundId -> number of recorded participations.
    mapping(bytes32 => uint256) public participationCount;

    // ------------------------------------------------------------------ events
    event FundingRoundCreated(
        bytes32 indexed roundId, bytes32 indexed municipalityId, uint256 budgetCap, uint64 startsAt, uint64 endsAt
    );
    event FundingRoundClosed(bytes32 indexed roundId, uint256 allocated);
    event ProjectRegistered(
        bytes32 indexed projectId,
        bytes32 indexed roundId,
        bytes32 indexed municipalityId,
        uint256 allocation,
        bytes32 commitment
    );
    event ProjectStatusChanged(bytes32 indexed projectId, ProjectStatus status);
    event TrancheRegistered(
        bytes32 indexed trancheId, bytes32 indexed projectId, bytes32 indexed milestoneId, uint256 amount
    );
    event TrancheApproved(bytes32 indexed trancheId, bytes32 indexed projectId, uint256 approvedAmount, address approver);
    event TrancheReleased(
        bytes32 indexed trancheId,
        bytes32 indexed projectId,
        bytes32 indexed settlementId,
        bytes32 milestoneId,
        uint256 amount,
        bytes32 settlementCommitment,
        address releasedBy
    );
    event CredentialIssued(bytes32 indexed commitment, bytes32 indexed municipalityId, uint64 expiresAt);
    event CredentialRevoked(bytes32 indexed commitment, bytes32 indexed municipalityId);
    event ParticipationRecorded(bytes32 indexed roundId, bytes32 indexed nullifier, bytes32 indexed proposalId);

    // ------------------------------------------------------------------ errors (cheaper and more precise than strings)
    error ZeroId();
    error ZeroAmount();
    error InvalidWindow(uint64 startsAt, uint64 endsAt);
    error RoundAlreadyExists(bytes32 roundId);
    error RoundNotFound(bytes32 roundId);
    error RoundClosed(bytes32 roundId);
    error BudgetCapExceeded(bytes32 roundId, uint256 requested, uint256 available);
    error ProjectAlreadyExists(bytes32 projectId);
    error ProjectNotFound(bytes32 projectId);
    error ProjectNotActive(bytes32 projectId, ProjectStatus status);
    error InvalidStatusTransition(bytes32 projectId, ProjectStatus from, ProjectStatus to);
    error AllocationExceeded(bytes32 projectId, uint256 requested, uint256 available);
    error TrancheAlreadyExists(bytes32 trancheId);
    error TrancheNotFound(bytes32 trancheId);
    error InvalidTrancheStatus(bytes32 trancheId, TrancheStatus current, TrancheStatus expected);
    error ApprovedAmountTooHigh(bytes32 trancheId, uint256 approvedAmount, uint256 plannedAmount);
    error SettlementAlreadyUsed(bytes32 settlementId);
    error CommitmentAlreadyUsed(bytes32 commitment);
    error CredentialAlreadyIssued(bytes32 commitment);
    error InvalidExpiry(uint64 expiresAt);
    error CredentialNotValid(bytes32 commitment, CredentialStatus status);
    error WrongMunicipality(bytes32 commitment, bytes32 expected, bytes32 actual);
    error RoundNotOpen(bytes32 roundId, uint64 startsAt, uint64 endsAt, uint256 nowTs);
    error NullifierAlreadyUsed(bytes32 roundId, bytes32 nullifier);
    error SoulboundNonTransferable();

    /// @param admin    receives DEFAULT_ADMIN_ROLE (grants/revokes roles, can pause). Use a multisig in production.
    /// @param treasury receives TREASURY_ROLE and CREDENTIAL_ISSUER_ROLE in the demo setup.
    constructor(address admin, address treasury) {
        if (admin == address(0) || treasury == address(0)) revert ZeroId();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(TREASURY_ROLE, treasury);
        _grantRole(CREDENTIAL_ISSUER_ROLE, treasury);
    }

    // ------------------------------------------------------------------ emergency stop
    function pause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _pause();
    }

    function unpause() external onlyRole(DEFAULT_ADMIN_ROLE) {
        _unpause();
    }

    // ------------------------------------------------------------------ funding rounds
    function createFundingRound(bytes32 roundId, bytes32 municipalityId, uint256 budgetCap, uint64 startsAt, uint64 endsAt)
        external
        onlyRole(TREASURY_ROLE)
        whenNotPaused
    {
        if (roundId == bytes32(0) || municipalityId == bytes32(0)) revert ZeroId();
        if (budgetCap == 0) revert ZeroAmount();
        if (endsAt <= startsAt) revert InvalidWindow(startsAt, endsAt);
        if (_rounds[roundId].exists) revert RoundAlreadyExists(roundId);

        _rounds[roundId] = FundingRound(municipalityId, budgetCap, 0, startsAt, endsAt, true, false);
        emit FundingRoundCreated(roundId, municipalityId, budgetCap, startsAt, endsAt);
    }

    function closeFundingRound(bytes32 roundId) external onlyRole(TREASURY_ROLE) whenNotPaused {
        FundingRound storage r = _existingRound(roundId);
        if (r.closed) revert RoundClosed(roundId);
        r.closed = true;
        emit FundingRoundClosed(roundId, r.allocated);
    }

    // ------------------------------------------------------------------ projects
    function registerProject(bytes32 projectId, bytes32 roundId, uint256 allocation, bytes32 commitment)
        external
        onlyRole(TREASURY_ROLE)
        whenNotPaused
    {
        if (projectId == bytes32(0)) revert ZeroId();
        if (allocation == 0) revert ZeroAmount();
        if (_projects[projectId].status != ProjectStatus.None) revert ProjectAlreadyExists(projectId);
        FundingRound storage r = _existingRound(roundId);
        if (r.closed) revert RoundClosed(roundId);
        uint256 available = r.budgetCap - r.allocated;
        if (allocation > available) revert BudgetCapExceeded(roundId, allocation, available);

        r.allocated += allocation;
        _projects[projectId] = Project(roundId, r.municipalityId, allocation, 0, 0, commitment, ProjectStatus.Active);
        emit ProjectRegistered(projectId, roundId, r.municipalityId, allocation, commitment);
    }

    /// @notice Active <-> Suspended (e.g. during an audit), Active/Suspended -> Completed (final).
    function setProjectStatus(bytes32 projectId, ProjectStatus newStatus)
        external
        onlyRole(TREASURY_ROLE)
        whenNotPaused
    {
        Project storage p = _existingProject(projectId);
        ProjectStatus from = p.status;
        bool allowed = (
            from == ProjectStatus.Active && (newStatus == ProjectStatus.Suspended || newStatus == ProjectStatus.Completed)
        ) || (from == ProjectStatus.Suspended && (newStatus == ProjectStatus.Active || newStatus == ProjectStatus.Completed));
        if (!allowed) revert InvalidStatusTransition(projectId, from, newStatus);
        p.status = newStatus;
        emit ProjectStatusChanged(projectId, newStatus);
    }

    // ------------------------------------------------------------------ tranches (one per milestone)
    function registerTranche(bytes32 trancheId, bytes32 projectId, bytes32 milestoneId, uint256 amount)
        external
        onlyRole(TREASURY_ROLE)
        whenNotPaused
    {
        if (trancheId == bytes32(0) || milestoneId == bytes32(0)) revert ZeroId();
        if (amount == 0) revert ZeroAmount();
        if (_tranches[trancheId].status != TrancheStatus.None) revert TrancheAlreadyExists(trancheId);
        Project storage p = _activeProject(projectId);
        uint256 available = p.allocation - p.trancheTotal;
        if (amount > available) revert AllocationExceeded(projectId, amount, available);

        p.trancheTotal += amount;
        _tranches[trancheId] =
            Tranche(projectId, milestoneId, amount, 0, TrancheStatus.Registered, bytes32(0), bytes32(0), 0, 0, address(0));
        emit TrancheRegistered(trancheId, projectId, milestoneId, amount);
    }

    /// @notice Human gate on-chain: the treasury approves an amount <= the planned tranche amount.
    function approveTranche(bytes32 trancheId, uint256 approvedAmount) external onlyRole(TREASURY_ROLE) whenNotPaused {
        Tranche storage t = _existingTranche(trancheId);
        if (t.status != TrancheStatus.Registered) {
            revert InvalidTrancheStatus(trancheId, t.status, TrancheStatus.Registered);
        }
        _activeProject(t.projectId);
        if (approvedAmount == 0) revert ZeroAmount();
        if (approvedAmount > t.amount) revert ApprovedAmountTooHigh(trancheId, approvedAmount, t.amount);

        t.approvedAmount = approvedAmount;
        t.status = TrancheStatus.Approved;
        // uint64 seconds overflow in ~585 billion years: truncation is impossible in practice.
        // forge-lint: disable-next-line(unsafe-typecast)
        t.approvedAt = uint64(block.timestamp);
        emit TrancheApproved(trancheId, t.projectId, approvedAmount, msg.sender);
    }

    /// @notice Release an approved tranche exactly once.
    /// @param settlementId keccak256 of the Django SettlementRecord.idempotency_key (replay protection)
    /// @param settlementCommitment salted commitment binding this payment to its verified evidence set
    function releaseTranche(bytes32 trancheId, bytes32 settlementId, bytes32 settlementCommitment)
        external
        onlyRole(SETTLEMENT_AGENT_ROLE)
        whenNotPaused
    {
        // checks
        if (settlementId == bytes32(0) || settlementCommitment == bytes32(0)) revert ZeroId();
        Tranche storage t = _existingTranche(trancheId);
        if (t.status != TrancheStatus.Approved) revert InvalidTrancheStatus(trancheId, t.status, TrancheStatus.Approved);
        if (trancheOfSettlement[settlementId] != bytes32(0)) revert SettlementAlreadyUsed(settlementId);
        if (trancheOfCommitment[settlementCommitment] != bytes32(0)) revert CommitmentAlreadyUsed(settlementCommitment);
        Project storage p = _activeProject(t.projectId);
        uint256 available = p.allocation - p.released;
        if (t.approvedAmount > available) revert AllocationExceeded(t.projectId, t.approvedAmount, available);

        // effects (no external interactions follow)
        p.released += t.approvedAmount;
        t.status = TrancheStatus.Released;
        t.settlementId = settlementId;
        t.settlementCommitment = settlementCommitment;
        // forge-lint: disable-next-line(unsafe-typecast)
        t.releasedAt = uint64(block.timestamp);
        t.releasedBy = msg.sender;
        trancheOfSettlement[settlementId] = trancheId;
        trancheOfCommitment[settlementCommitment] = trancheId;
        releasedTrancheCount += 1;
        emit TrancheReleased(
            trancheId, t.projectId, settlementId, t.milestoneId, t.approvedAmount, settlementCommitment, msg.sender
        );
    }

    // ------------------------------------------------------------------ public read API (dashboard, auditors, Web3.py)
    function getFundingRound(bytes32 roundId) external view returns (FundingRound memory) {
        return _rounds[roundId];
    }

    function getProject(bytes32 projectId) external view returns (Project memory) {
        return _projects[projectId];
    }

    function getTranche(bytes32 trancheId) external view returns (Tranche memory) {
        return _tranches[trancheId];
    }

    function getProjectAllocation(bytes32 projectId)
        external
        view
        returns (uint256 allocation, uint256 trancheTotal, uint256 released, uint256 remaining)
    {
        Project storage p = _projects[projectId];
        return (p.allocation, p.trancheTotal, p.released, p.allocation - p.released);
    }

    function getSettlementStatus(bytes32 trancheId)
        external
        view
        returns (
            TrancheStatus status,
            uint256 approvedAmount,
            bytes32 settlementId,
            bytes32 settlementCommitment,
            uint64 releasedAt
        )
    {
        Tranche storage t = _tranches[trancheId];
        return (t.status, t.approvedAmount, t.settlementId, t.settlementCommitment, t.releasedAt);
    }

    /// @notice Anyone holding a settlement commitment can check what it settled.
    function verifySettlement(bytes32 settlementCommitment)
        external
        view
        returns (bool exists, bytes32 trancheId, bytes32 projectId, uint256 amount, uint64 releasedAt)
    {
        trancheId = trancheOfCommitment[settlementCommitment];
        if (trancheId == bytes32(0)) return (false, bytes32(0), bytes32(0), 0, 0);
        Tranche storage t = _tranches[trancheId];
        return (true, trancheId, t.projectId, t.approvedAmount, t.releasedAt);
    }

    // ------------------------------------------------------------------ soulbound residency credentials
    // Time checks use block.timestamp. Validators can shift it by a few seconds at most; expiry dates and voting
    // windows are measured in days, so this drift cannot change an outcome in practice (accepted, documented risk).
    /// @notice Issue a non-transferable residency credential after the issuer verified residency OFF-chain.
    /// @param commitment     H(voterSecret, municipalityId, salt), computed off-chain (no personal data on-chain)
    /// @param municipalityId Django Municipality UUID as bytes32
    /// @param expiresAt      unix time after which the credential is no longer valid (e.g. end of fiscal year)
    /// @dev A commitment can never be re-issued, even after revocation or expiry: renewal = new commitment.
    function issueCredential(bytes32 commitment, bytes32 municipalityId, uint64 expiresAt)
        external
        onlyRole(CREDENTIAL_ISSUER_ROLE)
        whenNotPaused
    {
        if (commitment == bytes32(0) || municipalityId == bytes32(0)) revert ZeroId();
        if (_credentials[commitment].issuedAt != 0) revert CredentialAlreadyIssued(commitment);
        // forge-lint: disable-next-line(block-timestamp)
        if (expiresAt <= block.timestamp) revert InvalidExpiry(expiresAt);

        // forge-lint: disable-next-line(unsafe-typecast)
        _credentials[commitment] = Credential(municipalityId, uint64(block.timestamp), expiresAt, false);
        emit CredentialIssued(commitment, municipalityId, expiresAt);
    }

    /// @notice Revoke a credential (resident moved, fraud detected...). Revocation is permanent.
    function revokeCredential(bytes32 commitment) external onlyRole(CREDENTIAL_ISSUER_ROLE) {
        CredentialStatus status = credentialStatus(commitment);
        if (status != CredentialStatus.Active && status != CredentialStatus.Expired) {
            revert CredentialNotValid(commitment, status);
        }
        _credentials[commitment].revoked = true;
        emit CredentialRevoked(commitment, _credentials[commitment].municipalityId);
    }

    /// @notice Soulbound: there is deliberately no way to move a credential to another holder.
    function transferCredential(bytes32, address) external pure {
        revert SoulboundNonTransferable();
    }

    function credentialStatus(bytes32 commitment) public view returns (CredentialStatus) {
        Credential storage c = _credentials[commitment];
        if (c.issuedAt == 0) return CredentialStatus.None;
        if (c.revoked) return CredentialStatus.Revoked;
        // forge-lint: disable-next-line(block-timestamp)
        if (block.timestamp >= c.expiresAt) return CredentialStatus.Expired;
        return CredentialStatus.Active;
    }

    function getCredential(bytes32 commitment) external view returns (Credential memory) {
        return _credentials[commitment];
    }

    /// @notice Verification interface for the backend / ZKSoulboundResidencyVoterSkill:
    ///         is this credential currently valid for this municipality?
    function isCredentialValid(bytes32 commitment, bytes32 municipalityId) public view returns (bool) {
        return credentialStatus(commitment) == CredentialStatus.Active
            && _credentials[commitment].municipalityId == municipalityId;
    }

    // ------------------------------------------------------------------ round-specific participation (anti double-vote)
    /// @notice Record that an eligible resident supported a proposal in a funding round.
    /// @param nullifier H("baladiya.vote.v1", voterSecret, roundId, proposalId), computed off-chain. It is unique per
    ///        (voter, round, proposal), reveals nothing about the voter, and differs across rounds, so nullifiers of
    ///        different rounds cannot be linked to each other.
    /// @dev   The contract cannot check how the nullifier was derived (that would require a ZK proof); it enforces
    ///        credential validity, municipality, round window and one-time use. See contracts/README.md (Privacy).
    function recordParticipation(bytes32 roundId, bytes32 credentialCommitment, bytes32 nullifier, bytes32 proposalId)
        external
        onlyRole(PARTICIPATION_RELAYER_ROLE)
        whenNotPaused
    {
        if (nullifier == bytes32(0) || proposalId == bytes32(0)) revert ZeroId();
        FundingRound storage r = _existingRound(roundId);
        if (r.closed) revert RoundClosed(roundId);
        // forge-lint: disable-next-line(block-timestamp)
        if (block.timestamp < r.startsAt || block.timestamp >= r.endsAt) {
            revert RoundNotOpen(roundId, r.startsAt, r.endsAt, block.timestamp);
        }
        CredentialStatus status = credentialStatus(credentialCommitment);
        if (status != CredentialStatus.Active) revert CredentialNotValid(credentialCommitment, status);
        bytes32 credentialMunicipality = _credentials[credentialCommitment].municipalityId;
        if (credentialMunicipality != r.municipalityId) {
            revert WrongMunicipality(credentialCommitment, r.municipalityId, credentialMunicipality);
        }
        if (nullifierUsed[roundId][nullifier]) revert NullifierAlreadyUsed(roundId, nullifier);

        nullifierUsed[roundId][nullifier] = true;
        participationCount[roundId] += 1;
        emit ParticipationRecorded(roundId, nullifier, proposalId);
    }

    // ------------------------------------------------------------------ internal helpers
    function _existingRound(bytes32 roundId) private view returns (FundingRound storage r) {
        r = _rounds[roundId];
        if (!r.exists) revert RoundNotFound(roundId);
    }

    function _existingProject(bytes32 projectId) private view returns (Project storage p) {
        p = _projects[projectId];
        if (p.status == ProjectStatus.None) revert ProjectNotFound(projectId);
    }

    function _activeProject(bytes32 projectId) private view returns (Project storage p) {
        p = _existingProject(projectId);
        if (p.status != ProjectStatus.Active) revert ProjectNotActive(projectId, p.status);
    }

    function _existingTranche(bytes32 trancheId) private view returns (Tranche storage t) {
        t = _tranches[trancheId];
        if (t.status == TrancheStatus.None) revert TrancheNotFound(trancheId);
    }
}
