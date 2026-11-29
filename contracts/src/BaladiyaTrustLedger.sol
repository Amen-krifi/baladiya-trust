// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title BaladiyaTrustLedger — verifiable municipal public-works settlements (Track 4)
/// @notice Stores ONLY public identifiers, amounts (millimes) and cryptographic commitments.
///         No names, emails, addresses, identity documents or private GPS coordinates.
/// @dev Two-party control: the municipal treasury (owner) approves a tranche on-chain; an
///      authorized settlement agent (LangGraph AGENT_SERVICE key) can only settle exactly that
///      approved amount, once, within the project's approved remaining budget.
contract BaladiyaTrustLedger {
    address public owner;
    mapping(address => bool) public settlementAgents;

    struct Project {
        bool registered;
        bool active;
        uint256 approvedAmount;   // millimes (1 TND = 1000)
        uint256 settledAmount;    // millimes
        bytes32 projectCommitment;
        string municipality;
    }

    struct Settlement {
        bytes32 projectId;
        uint256 milestoneIndex;
        uint256 amount;
        string agentThreadId;
        uint256 timestamp;
        address verifier;
    }

    struct Credential {
        bool active;
        uint256 issuedAt;
        bytes32 municipalityHash;
    }

    mapping(bytes32 => Project) public projects;
    mapping(bytes32 => mapping(uint256 => uint256)) public approvedTranche;  // projectId => milestone => amount
    mapping(bytes32 => mapping(uint256 => bool)) public milestoneSettled;
    mapping(bytes32 => Settlement) public settlements;                       // commitment => settlement
    mapping(bytes32 => Credential) public credentials;                       // soulbound residency commitment
    mapping(bytes32 => bool) public nullifierUsed;                           // anti double-vote
    bytes32[] public settlementHashes;

    event ProjectRegistered(bytes32 indexed projectId, uint256 approvedAmount, bytes32 projectCommitment, string municipality);
    event ProjectStatusChanged(bytes32 indexed projectId, bool active);
    event TrancheApproved(bytes32 indexed projectId, uint256 indexed milestoneIndex, uint256 amount, address approver);
    event TrancheSettled(bytes32 indexed zkCommitmentHash, bytes32 indexed projectId, uint256 milestoneIndex, uint256 amount, string agentThreadId, uint256 timestamp);
    event CredentialIssued(bytes32 indexed commitment, bytes32 municipalityHash, uint256 timestamp);
    event CredentialRevoked(bytes32 indexed commitment, uint256 timestamp);
    event VoteNullified(bytes32 indexed nullifier, bytes32 indexed projectId, uint256 timestamp);
    event AgentAuthorizationChanged(address indexed agent, bool allowed);

    modifier onlyOwner() {
        require(msg.sender == owner, "Only municipal treasury");
        _;
    }

    modifier onlyAgentOrOwner() {
        require(msg.sender == owner || settlementAgents[msg.sender], "Not an authorized settlement agent");
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    function setSettlementAgent(address agent, bool allowed) external onlyOwner {
        settlementAgents[agent] = allowed;
        emit AgentAuthorizationChanged(agent, allowed);
    }

    // ---------------------------------------------------------------- projects & tranches
    function registerProject(bytes32 projectId, uint256 approvedAmount, bytes32 projectCommitment, string calldata municipality)
        external onlyOwner
    {
        require(!projects[projectId].registered, "Project already registered");
        require(approvedAmount > 0, "Approved amount must be positive");
        projects[projectId] = Project(true, true, approvedAmount, 0, projectCommitment, municipality);
        emit ProjectRegistered(projectId, approvedAmount, projectCommitment, municipality);
    }

    function setProjectActive(bytes32 projectId, bool active) external onlyOwner {
        require(projects[projectId].registered, "Unknown project");
        projects[projectId].active = active;
        emit ProjectStatusChanged(projectId, active);
    }

    function approveTranche(bytes32 projectId, uint256 milestoneIndex, uint256 amount) external onlyOwner {
        Project storage p = projects[projectId];
        require(p.registered && p.active, "Project not approved/active");
        require(!milestoneSettled[projectId][milestoneIndex], "Milestone already settled");
        require(amount > 0 && p.settledAmount + amount <= p.approvedAmount, "Tranche exceeds approved remaining budget");
        approvedTranche[projectId][milestoneIndex] = amount;
        emit TrancheApproved(projectId, milestoneIndex, amount, msg.sender);
    }

    function settleTranche(
        bytes32 projectId,
        uint256 milestoneIndex,
        uint256 amount,
        bytes32 zkCommitmentHash,
        string calldata agentThreadId
    ) external onlyAgentOrOwner {
        Project storage p = projects[projectId];
        require(p.registered && p.active, "Project not approved/active");
        require(settlements[zkCommitmentHash].timestamp == 0, "Commitment already anchored");
        require(!milestoneSettled[projectId][milestoneIndex], "Milestone already settled");
        require(approvedTranche[projectId][milestoneIndex] == amount && amount > 0, "Tranche not approved by treasury");
        require(p.settledAmount + amount <= p.approvedAmount, "Tranche exceeds approved remaining budget");

        p.settledAmount += amount;
        milestoneSettled[projectId][milestoneIndex] = true;
        settlements[zkCommitmentHash] = Settlement(projectId, milestoneIndex, amount, agentThreadId, block.timestamp, msg.sender);
        settlementHashes.push(zkCommitmentHash);
        emit TrancheSettled(zkCommitmentHash, projectId, milestoneIndex, amount, agentThreadId, block.timestamp);
    }

    // ---------------------------------------------------------------- soulbound credentials
    function issueCredential(bytes32 commitment, bytes32 municipalityHash) external onlyOwner {
        require(credentials[commitment].issuedAt == 0, "Credential commitment already used");
        credentials[commitment] = Credential(true, block.timestamp, municipalityHash);
        emit CredentialIssued(commitment, municipalityHash, block.timestamp);
    }

    function revokeCredential(bytes32 commitment) external onlyOwner {
        require(credentials[commitment].active, "Credential not active");
        credentials[commitment].active = false;
        emit CredentialRevoked(commitment, block.timestamp);
    }

    /// @notice Soulbound: there is deliberately no way to move a credential to another holder.
    function transferCredential(bytes32, address) external pure {
        revert("Soulbound: credential is non-transferable");
    }

    function recordVote(bytes32 commitment, bytes32 nullifier, bytes32 projectId) external onlyAgentOrOwner {
        require(credentials[commitment].active, "Credential not active");
        require(!nullifierUsed[nullifier], "Nullifier already used (double vote)");
        nullifierUsed[nullifier] = true;
        emit VoteNullified(nullifier, projectId, block.timestamp);
    }

    // ---------------------------------------------------------------- public verification
    function verifySettlement(bytes32 zkCommitmentHash)
        external view returns (bool exists, bytes32 projectId, uint256 milestoneIndex, uint256 amount, uint256 timestamp)
    {
        Settlement storage s = settlements[zkCommitmentHash];
        return (s.timestamp != 0, s.projectId, s.milestoneIndex, s.amount, s.timestamp);
    }

    function remainingBudget(bytes32 projectId) external view returns (uint256) {
        Project storage p = projects[projectId];
        return p.approvedAmount - p.settledAmount;
    }

    function settlementCount() external view returns (uint256) {
        return settlementHashes.length;
    }
}
