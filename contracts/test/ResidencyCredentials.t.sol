// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {BaladiyaTrustLedger} from "../src/BaladiyaTrustLedger.sol";

/// @notice Phase 3 tests: soulbound residency credentials (expiry, revocation, municipality binding)
///         and round-specific nullifiers against double participation. Checklist A.18.
contract ResidencyCredentialsTest is Test {
    BaladiyaTrustLedger internal ledger;

    address internal admin = makeAddr("admin");
    address internal issuer = makeAddr("issuer"); // treasury also holds CREDENTIAL_ISSUER_ROLE in the demo setup
    address internal relayer = makeAddr("relayer"); // backend key recording participation
    address internal citizen = makeAddr("citizen");

    bytes32 internal constant TUNIS = bytes32(uint256(0x1001));
    bytes32 internal constant SFAX = bytes32(uint256(0x1002));
    bytes32 internal constant ROUND_1 = bytes32(uint256(0x2001));
    bytes32 internal constant ROUND_2 = bytes32(uint256(0x2002));
    bytes32 internal constant SFAX_ROUND = bytes32(uint256(0x2003));
    bytes32 internal constant PROPOSAL_A = bytes32(uint256(0x6001));
    bytes32 internal constant PROPOSAL_B = bytes32(uint256(0x6002));

    // Off-chain values held by the backend (never sent on-chain): voter secret and salt.
    bytes32 internal constant VOTER_SECRET = keccak256("hmac(pepper, user-uuid)");
    bytes32 internal constant SALT = keccak256("random-256-bit-salt");

    bytes32 internal commitment;
    uint64 internal expiresAt;

    function setUp() public {
        vm.warp(1_780_000_000); // a realistic "now" (2026)
        ledger = new BaladiyaTrustLedger(admin, issuer);
        bytes32 relayerRole = ledger.PARTICIPATION_RELAYER_ROLE();
        vm.prank(admin);
        ledger.grantRole(relayerRole, relayer);

        commitment = credentialCommitment(VOTER_SECRET, TUNIS, SALT);
        expiresAt = uint64(block.timestamp + 365 days);

        uint64 start = uint64(block.timestamp);
        vm.startPrank(issuer); // issuer also holds TREASURY_ROLE in this setup
        ledger.createFundingRound(ROUND_1, TUNIS, 100_000_000, start, start + 30 days);
        ledger.createFundingRound(ROUND_2, TUNIS, 100_000_000, start + 60 days, start + 90 days);
        ledger.createFundingRound(SFAX_ROUND, SFAX, 100_000_000, start, start + 30 days);
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ off-chain derivations (documented for B / A)
    function credentialCommitment(bytes32 secret, bytes32 municipalityId, bytes32 salt) internal pure returns (bytes32) {
        return keccak256(abi.encode("baladiya.credential.v1", secret, municipalityId, salt));
    }

    function nullifierOf(bytes32 secret, bytes32 roundId, bytes32 proposalId) internal pure returns (bytes32) {
        return keccak256(abi.encode("baladiya.vote.v1", secret, roundId, proposalId));
    }

    function _issue() internal {
        vm.prank(issuer);
        ledger.issueCredential(commitment, TUNIS, expiresAt);
    }

    function _participate(bytes32 roundId, bytes32 proposalId) internal {
        vm.prank(relayer);
        ledger.recordParticipation(roundId, commitment, nullifierOf(VOTER_SECRET, roundId, proposalId), proposalId);
    }

    function _unauthorized(address who, bytes32 role) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, who, role);
    }

    // ------------------------------------------------------------------ issuance
    function test_AuthorizedIssuance() public {
        vm.expectEmit(true, true, false, true);
        emit BaladiyaTrustLedger.CredentialIssued(commitment, TUNIS, expiresAt);
        _issue();
        assertEq(uint8(ledger.credentialStatus(commitment)), uint8(BaladiyaTrustLedger.CredentialStatus.Active));
        assertTrue(ledger.isCredentialValid(commitment, TUNIS));
        BaladiyaTrustLedger.Credential memory c = ledger.getCredential(commitment);
        assertEq(c.municipalityId, TUNIS);
        assertEq(c.expiresAt, expiresAt);
    }

    function test_RevertWhen_UnauthorizedIssuance() public {
        vm.expectRevert(_unauthorized(citizen, ledger.CREDENTIAL_ISSUER_ROLE()));
        vm.prank(citizen);
        ledger.issueCredential(commitment, TUNIS, expiresAt);

        vm.expectRevert(_unauthorized(relayer, ledger.CREDENTIAL_ISSUER_ROLE())); // backend relayer cannot self-issue
        vm.prank(relayer);
        ledger.issueCredential(commitment, TUNIS, expiresAt);
    }

    function test_RevertWhen_IssuanceIsInvalid() public {
        vm.startPrank(issuer);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.InvalidExpiry.selector, uint64(block.timestamp)));
        ledger.issueCredential(commitment, TUNIS, uint64(block.timestamp)); // already expired
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.issueCredential(bytes32(0), TUNIS, expiresAt);
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.issueCredential(commitment, bytes32(0), expiresAt);
        ledger.issueCredential(commitment, TUNIS, expiresAt);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.CredentialAlreadyIssued.selector, commitment));
        ledger.issueCredential(commitment, TUNIS, expiresAt); // duplicate
        vm.stopPrank();
    }

    function test_CredentialTransferIsRejected() public {
        _issue();
        vm.expectRevert(BaladiyaTrustLedger.SoulboundNonTransferable.selector);
        vm.prank(citizen);
        ledger.transferCredential(commitment, makeAddr("buyer"));
    }

    // ------------------------------------------------------------------ expiry and revocation
    function test_ExpiredCredentialIsRejected() public {
        _issue();
        vm.warp(expiresAt); // exactly at expiry -> no longer valid
        assertEq(uint8(ledger.credentialStatus(commitment)), uint8(BaladiyaTrustLedger.CredentialStatus.Expired));
        assertFalse(ledger.isCredentialValid(commitment, TUNIS));
    }

    function test_RevertWhen_ExpiredCredentialParticipates() public {
        _issue();
        uint64 start = uint64(block.timestamp);
        vm.prank(issuer);
        ledger.createFundingRound(bytes32(uint256(0x2009)), TUNIS, 1, start, uint64(expiresAt + 30 days));
        vm.warp(expiresAt + 1);
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.CredentialNotValid.selector, commitment, BaladiyaTrustLedger.CredentialStatus.Expired
            )
        );
        vm.prank(relayer);
        ledger.recordParticipation(bytes32(uint256(0x2009)), commitment, keccak256("n"), PROPOSAL_A);
    }

    function test_RevokedCredentialIsRejectedAndCannotBeReissued() public {
        _issue();
        vm.prank(issuer);
        ledger.revokeCredential(commitment);
        assertEq(uint8(ledger.credentialStatus(commitment)), uint8(BaladiyaTrustLedger.CredentialStatus.Revoked));

        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.CredentialNotValid.selector, commitment, BaladiyaTrustLedger.CredentialStatus.Revoked
            )
        );
        _participate(ROUND_1, PROPOSAL_A);

        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.CredentialAlreadyIssued.selector, commitment));
        vm.prank(issuer);
        ledger.issueCredential(commitment, TUNIS, expiresAt); // revocation is permanent

        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.CredentialNotValid.selector, commitment, BaladiyaTrustLedger.CredentialStatus.Revoked
            )
        );
        vm.prank(issuer);
        ledger.revokeCredential(commitment); // no double revocation
    }

    function test_RevertWhen_UnauthorizedRevocation() public {
        _issue();
        vm.expectRevert(_unauthorized(citizen, ledger.CREDENTIAL_ISSUER_ROLE()));
        vm.prank(citizen);
        ledger.revokeCredential(commitment);
    }

    function test_RevertWhen_UnknownCredentialParticipates() public {
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.CredentialNotValid.selector, commitment, BaladiyaTrustLedger.CredentialStatus.None
            )
        );
        _participate(ROUND_1, PROPOSAL_A);
    }

    // ------------------------------------------------------------------ municipality binding
    function test_RevertWhen_CredentialFromAnotherMunicipality() public {
        _issue(); // Tunis credential
        assertFalse(ledger.isCredentialValid(commitment, SFAX));
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.WrongMunicipality.selector, commitment, SFAX, TUNIS));
        vm.prank(relayer);
        ledger.recordParticipation(SFAX_ROUND, commitment, nullifierOf(VOTER_SECRET, SFAX_ROUND, PROPOSAL_A), PROPOSAL_A);
    }

    // ------------------------------------------------------------------ participation and nullifiers
    function test_RecordParticipation() public {
        _issue();
        bytes32 n = nullifierOf(VOTER_SECRET, ROUND_1, PROPOSAL_A);
        vm.expectEmit(true, true, true, true);
        emit BaladiyaTrustLedger.ParticipationRecorded(ROUND_1, n, PROPOSAL_A);
        _participate(ROUND_1, PROPOSAL_A);
        assertTrue(ledger.nullifierUsed(ROUND_1, n));
        assertEq(ledger.participationCount(ROUND_1), 1);
    }

    function test_RevertWhen_DuplicateNullifier() public {
        _issue();
        _participate(ROUND_1, PROPOSAL_A);
        bytes32 n = nullifierOf(VOTER_SECRET, ROUND_1, PROPOSAL_A);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.NullifierAlreadyUsed.selector, ROUND_1, n));
        _participate(ROUND_1, PROPOSAL_A); // replayed participation request
    }

    function test_SameVoterCanSupportDifferentProposalsOnce() public {
        _issue();
        _participate(ROUND_1, PROPOSAL_A);
        _participate(ROUND_1, PROPOSAL_B); // QF: one contribution per proposal
        assertEq(ledger.participationCount(ROUND_1), 2);
    }

    function test_NullifiersAreRoundSpecificAndUnlinkable() public {
        _issue();
        bytes32 n1 = nullifierOf(VOTER_SECRET, ROUND_1, PROPOSAL_A);
        bytes32 n2 = nullifierOf(VOTER_SECRET, ROUND_2, PROPOSAL_A);
        assertTrue(n1 != n2); // same voter, same proposal, different round -> unrelated values
        _participate(ROUND_1, PROPOSAL_A);
        vm.warp(block.timestamp + 60 days); // round 2 opens
        _participate(ROUND_2, PROPOSAL_A);
        assertTrue(ledger.nullifierUsed(ROUND_1, n1));
        assertFalse(ledger.nullifierUsed(ROUND_1, n2));
    }

    function test_RevertWhen_RoundNotOpen() public {
        _issue();
        // ROUND_2 opens in 60 days
        vm.expectRevert(); // RoundNotOpen(roundId, startsAt, endsAt, now)
        _participate(ROUND_2, PROPOSAL_A);
        // ROUND_1 has ended after 30 days
        vm.warp(block.timestamp + 30 days);
        BaladiyaTrustLedger.FundingRound memory r = ledger.getFundingRound(ROUND_1);
        vm.expectRevert(
            abi.encodeWithSelector(BaladiyaTrustLedger.RoundNotOpen.selector, ROUND_1, r.startsAt, r.endsAt, block.timestamp)
        );
        _participate(ROUND_1, PROPOSAL_A);
    }

    function test_RevertWhen_RoundClosedOrUnknown() public {
        _issue();
        vm.prank(issuer);
        ledger.closeFundingRound(ROUND_1);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.RoundClosed.selector, ROUND_1));
        _participate(ROUND_1, PROPOSAL_A);
        bytes32 unknown = bytes32(uint256(0xdead));
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.RoundNotFound.selector, unknown));
        _participate(unknown, PROPOSAL_A);
    }

    function test_RevertWhen_UnauthorizedRecordsParticipation() public {
        _issue();
        vm.expectRevert(_unauthorized(citizen, ledger.PARTICIPATION_RELAYER_ROLE()));
        vm.prank(citizen);
        ledger.recordParticipation(ROUND_1, commitment, keccak256("n"), PROPOSAL_A);
    }

    /// @notice For any expiry offset, validity flips exactly at expiresAt.
    function testFuzz_ExpiryBoundary(uint64 lifetime, uint64 elapsed) public {
        lifetime = uint64(bound(lifetime, 1, 3650 days));
        elapsed = uint64(bound(elapsed, 0, 7300 days));
        uint64 exp = uint64(block.timestamp) + lifetime;
        vm.prank(issuer);
        ledger.issueCredential(commitment, TUNIS, exp);
        vm.warp(block.timestamp + elapsed);
        assertEq(ledger.isCredentialValid(commitment, TUNIS), block.timestamp < exp);
    }
}
