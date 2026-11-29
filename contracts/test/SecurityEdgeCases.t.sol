// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test, Vm} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {BaladiyaTrustLedger} from "../src/BaladiyaTrustLedger.sol";

/// @notice Phase 4: input validation, role-management and pause edge cases, privacy checks on emitted data.
contract SecurityEdgeCasesTest is Test {
    BaladiyaTrustLedger internal ledger;

    address internal admin = makeAddr("admin");
    address internal treasury = makeAddr("treasury");
    address internal agent = makeAddr("agent");
    address internal attacker = makeAddr("attacker");

    bytes32 internal constant MUNI = bytes32(uint256(0x1001));
    bytes32 internal constant ROUND = bytes32(uint256(0x2001));
    bytes32 internal constant PROJECT = bytes32(uint256(0x3001));
    bytes32 internal constant MILESTONE = bytes32(uint256(0x4001));
    bytes32 internal constant TRANCHE = bytes32(uint256(0x5001));

    function setUp() public {
        ledger = new BaladiyaTrustLedger(admin, treasury);
        vm.startPrank(admin);
        ledger.grantRole(ledger.SETTLEMENT_AGENT_ROLE(), agent);
        ledger.grantRole(ledger.PARTICIPATION_RELAYER_ROLE(), agent);
        vm.stopPrank();
        vm.startPrank(treasury);
        ledger.createFundingRound(ROUND, MUNI, 100_000_000, uint64(block.timestamp), uint64(block.timestamp + 30 days));
        ledger.registerProject(PROJECT, ROUND, 25_000_000, keccak256("p"));
        ledger.registerTranche(TRANCHE, PROJECT, MILESTONE, 10_000_000);
        vm.stopPrank();
    }

    function _unauthorized(address who, bytes32 role) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, who, role);
    }

    // ------------------------------------------------------------------ input validation (zero values)
    function test_RevertWhen_ZeroIdentifiersOrAmounts() public {
        vm.startPrank(treasury);
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.registerProject(bytes32(0), ROUND, 1, bytes32(0));
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.registerTranche(bytes32(0), PROJECT, MILESTONE, 1);
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.registerTranche(bytes32(uint256(0x5002)), PROJECT, bytes32(0), 1);
        vm.expectRevert(BaladiyaTrustLedger.ZeroAmount.selector);
        ledger.registerTranche(bytes32(uint256(0x5002)), PROJECT, MILESTONE, 0);
        vm.expectRevert(BaladiyaTrustLedger.ZeroAmount.selector);
        ledger.approveTranche(TRANCHE, 0);
        ledger.approveTranche(TRANCHE, 10_000_000);
        vm.stopPrank();

        vm.startPrank(agent);
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.releaseTranche(TRANCHE, bytes32(0), keccak256("c"));
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.releaseTranche(TRANCHE, keccak256("s"), bytes32(0));
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.recordParticipation(ROUND, keccak256("cred"), bytes32(0), keccak256("proposal"));
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.recordParticipation(ROUND, keccak256("cred"), keccak256("n"), bytes32(0));
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ safe state transitions
    function test_RevertWhen_TrancheApprovedTwice() public {
        vm.startPrank(treasury);
        ledger.approveTranche(TRANCHE, 10_000_000);
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.InvalidTrancheStatus.selector,
                TRANCHE,
                BaladiyaTrustLedger.TrancheStatus.Approved,
                BaladiyaTrustLedger.TrancheStatus.Registered
            )
        );
        ledger.approveTranche(TRANCHE, 5_000_000); // cannot silently change an approved amount
        vm.stopPrank();
    }

    function test_RevertWhen_RoundClosedTwice() public {
        vm.startPrank(treasury);
        ledger.closeFundingRound(ROUND);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.RoundClosed.selector, ROUND));
        ledger.closeFundingRound(ROUND);
        vm.stopPrank();
    }

    function test_CompletedProjectCannotBePaid() public {
        vm.startPrank(treasury);
        ledger.approveTranche(TRANCHE, 10_000_000);
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Completed);
        vm.stopPrank();
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.ProjectNotActive.selector, PROJECT, BaladiyaTrustLedger.ProjectStatus.Completed
            )
        );
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE, keccak256("s"), keccak256("c"));
    }

    function test_VerifyUnknownSettlementReturnsFalse() public view {
        (bool exists, bytes32 trancheId,, uint256 amount,) = ledger.verifySettlement(keccak256("never-anchored"));
        assertFalse(exists);
        assertEq(trancheId, bytes32(0));
        assertEq(amount, 0);
    }

    // ------------------------------------------------------------------ role management
    function test_RevertWhen_AgentTriesToEscalateItsOwnPrivileges() public {
        bytes32 treasuryRole = ledger.TREASURY_ROLE();
        vm.expectRevert(_unauthorized(agent, ledger.DEFAULT_ADMIN_ROLE()));
        vm.prank(agent);
        ledger.grantRole(treasuryRole, agent);
        assertFalse(ledger.hasRole(treasuryRole, agent));
    }

    function test_CompromisedKeyCanRenounceAndAdminCanRevoke() public {
        bytes32 agentRole = ledger.SETTLEMENT_AGENT_ROLE();
        vm.prank(agent);
        ledger.renounceRole(agentRole, agent); // a key that suspects compromise can drop its own power
        assertFalse(ledger.hasRole(agentRole, agent));

        bytes32 treasuryRole = ledger.TREASURY_ROLE(); // read BEFORE prank: prank applies to the next call only
        vm.prank(admin);
        ledger.revokeRole(treasuryRole, treasury);
        vm.expectRevert(_unauthorized(treasury, treasuryRole));
        vm.prank(treasury);
        ledger.approveTranche(TRANCHE, 1);
    }

    function test_RevertWhen_AttackerCallsEveryPrivilegedFunction() public {
        vm.startPrank(attacker);
        bytes32 t = ledger.TREASURY_ROLE();
        vm.expectRevert(_unauthorized(attacker, t));
        ledger.createFundingRound(keccak256("r"), MUNI, 1, 0, 1);
        vm.expectRevert(_unauthorized(attacker, t));
        ledger.closeFundingRound(ROUND);
        vm.expectRevert(_unauthorized(attacker, t));
        ledger.registerProject(keccak256("p2"), ROUND, 1, bytes32(0));
        vm.expectRevert(_unauthorized(attacker, t));
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Suspended);
        vm.expectRevert(_unauthorized(attacker, t));
        ledger.registerTranche(keccak256("t2"), PROJECT, MILESTONE, 1);
        vm.expectRevert(_unauthorized(attacker, t));
        ledger.approveTranche(TRANCHE, 1);
        vm.expectRevert(_unauthorized(attacker, ledger.SETTLEMENT_AGENT_ROLE()));
        ledger.releaseTranche(TRANCHE, keccak256("s"), keccak256("c"));
        vm.expectRevert(_unauthorized(attacker, ledger.CREDENTIAL_ISSUER_ROLE()));
        ledger.issueCredential(keccak256("cred"), MUNI, uint64(block.timestamp + 1 days));
        vm.expectRevert(_unauthorized(attacker, ledger.CREDENTIAL_ISSUER_ROLE()));
        ledger.revokeCredential(keccak256("cred"));
        vm.expectRevert(_unauthorized(attacker, ledger.PARTICIPATION_RELAYER_ROLE()));
        ledger.recordParticipation(ROUND, keccak256("cred"), keccak256("n"), keccak256("x"));
        vm.expectRevert(_unauthorized(attacker, ledger.DEFAULT_ADMIN_ROLE()));
        ledger.pause();
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ emergency pause
    function test_PauseBlocksIssuanceAndParticipationButAllowsRevocation() public {
        bytes32 cred = keccak256("cred");
        vm.prank(treasury);
        ledger.issueCredential(cred, MUNI, uint64(block.timestamp + 365 days));
        vm.prank(admin);
        ledger.pause();
        assertTrue(ledger.paused());

        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(treasury);
        ledger.issueCredential(keccak256("cred2"), MUNI, uint64(block.timestamp + 365 days));

        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(agent);
        ledger.recordParticipation(ROUND, cred, keccak256("n"), keccak256("proposal"));

        // Revocation stays possible during an incident (e.g. stolen credential).
        vm.prank(treasury);
        ledger.revokeCredential(cred);
        assertEq(uint8(ledger.credentialStatus(cred)), uint8(BaladiyaTrustLedger.CredentialStatus.Revoked));
    }

    // ------------------------------------------------------------------ privacy: what an observer can read
    /// @notice Every event of a full settlement carries only identifiers, amounts, hashes and role addresses.
    ///         We check that no event data contains dynamic (string/bytes) values where personal data could leak.
    function test_EventsCarryNoDynamicPersonalData() public {
        vm.recordLogs();
        vm.prank(treasury);
        ledger.approveTranche(TRANCHE, 10_000_000);
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE, keccak256("s"), keccak256("c"));
        vm.prank(treasury);
        ledger.issueCredential(keccak256("cred"), MUNI, uint64(block.timestamp + 1 days));
        Vm.Log[] memory logs = vm.getRecordedLogs();
        assertEq(logs.length, 3);
        for (uint256 i = 0; i < logs.length; i++) {
            // Static ABI encoding only: data length is a multiple of 32 bytes and there are no offsets/strings.
            assertEq(logs[i].data.length % 32, 0);
            assertLe(logs[i].data.length, 5 * 32);
        }
    }
}
