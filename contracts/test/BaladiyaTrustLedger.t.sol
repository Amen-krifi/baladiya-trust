// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {BaladiyaTrustLedger} from "../src/BaladiyaTrustLedger.sol";

/// @notice Phase 2 tests: roles, funding rounds, projects, tranches and settlement release.
///         Numbers in comments refer to the Person C assignment checklist (A.17).
contract BaladiyaTrustLedgerTest is Test {
    BaladiyaTrustLedger internal ledger;

    address internal admin = makeAddr("admin"); // DEFAULT_ADMIN_ROLE (role management, pause)
    address internal treasury = makeAddr("treasury"); // TREASURY_ROLE + CREDENTIAL_ISSUER_ROLE
    address internal agent = makeAddr("agent"); // SETTLEMENT_AGENT_ROLE
    address internal citizen = makeAddr("citizen"); // no role

    // Django UUIDs are encoded as bytes32 (see docs: uuid -> bytes32 by left-padding the 16 bytes).
    bytes32 internal constant MUNI = bytes32(uint256(0x1001));
    bytes32 internal constant ROUND = bytes32(uint256(0x2001));
    bytes32 internal constant PROJECT = bytes32(uint256(0x3001));
    bytes32 internal constant MILESTONE_1 = bytes32(uint256(0x4001));
    bytes32 internal constant MILESTONE_2 = bytes32(uint256(0x4002));
    bytes32 internal constant TRANCHE_1 = bytes32(uint256(0x5001));
    bytes32 internal constant TRANCHE_2 = bytes32(uint256(0x5002));

    uint256 internal constant CAP = 100_000_000; // 100,000 TND in millimes
    uint256 internal constant ALLOCATION = 25_000_000; // 25,000 TND
    uint64 internal startsAt;
    uint64 internal endsAt;

    function setUp() public {
        ledger = new BaladiyaTrustLedger(admin, treasury);
        bytes32 agentRole = ledger.SETTLEMENT_AGENT_ROLE();
        vm.prank(admin);
        ledger.grantRole(agentRole, agent);
        startsAt = uint64(block.timestamp);
        endsAt = startsAt + 30 days;
    }

    // ------------------------------------------------------------------ helpers
    function _round() internal {
        vm.prank(treasury);
        ledger.createFundingRound(ROUND, MUNI, CAP, startsAt, endsAt);
    }

    function _project() internal {
        _round();
        vm.prank(treasury);
        ledger.registerProject(PROJECT, ROUND, ALLOCATION, keccak256("project-data"));
    }

    function _approvedTranche(uint256 amount) internal {
        _project();
        vm.startPrank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, amount);
        ledger.approveTranche(TRANCHE_1, amount);
        vm.stopPrank();
    }

    function _unauthorized(address who, bytes32 role) internal pure returns (bytes memory) {
        return abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, who, role);
    }

    // ------------------------------------------------------------------ roles
    function test_RolesAreAssignedAtDeployment() public view {
        assertTrue(ledger.hasRole(ledger.DEFAULT_ADMIN_ROLE(), admin));
        assertTrue(ledger.hasRole(ledger.TREASURY_ROLE(), treasury));
        assertTrue(ledger.hasRole(ledger.CREDENTIAL_ISSUER_ROLE(), treasury));
        assertTrue(ledger.hasRole(ledger.SETTLEMENT_AGENT_ROLE(), agent));
        assertFalse(ledger.hasRole(ledger.SETTLEMENT_AGENT_ROLE(), treasury)); // separation of duties
    }

    function test_RevertWhen_DeployedWithZeroAddress() public {
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        new BaladiyaTrustLedger(address(0), treasury);
    }

    function test_RevertWhen_NonAdminGrantsRole() public {
        bytes32 agentRole = ledger.SETTLEMENT_AGENT_ROLE();
        vm.expectRevert(_unauthorized(treasury, ledger.DEFAULT_ADMIN_ROLE()));
        vm.prank(treasury);
        ledger.grantRole(agentRole, citizen);
    }

    // ------------------------------------------------------------------ funding rounds (1, 2, 11)
    function test_CreateFundingRound() public {
        vm.expectEmit(true, true, false, true);
        emit BaladiyaTrustLedger.FundingRoundCreated(ROUND, MUNI, CAP, startsAt, endsAt);
        _round();
        BaladiyaTrustLedger.FundingRound memory r = ledger.getFundingRound(ROUND);
        assertTrue(r.exists);
        assertEq(r.municipalityId, MUNI);
        assertEq(r.budgetCap, CAP);
        assertEq(r.allocated, 0);
        assertFalse(r.closed);
    }

    function test_RevertWhen_UnauthorizedCreatesFundingRound() public {
        vm.expectRevert(_unauthorized(citizen, ledger.TREASURY_ROLE()));
        vm.prank(citizen);
        ledger.createFundingRound(ROUND, MUNI, CAP, startsAt, endsAt);

        vm.expectRevert(_unauthorized(agent, ledger.TREASURY_ROLE())); // the AI agent cannot create budgets
        vm.prank(agent);
        ledger.createFundingRound(ROUND, MUNI, CAP, startsAt, endsAt);
    }

    function test_RevertWhen_FundingRoundIsInvalid() public {
        vm.startPrank(treasury);
        vm.expectRevert(BaladiyaTrustLedger.ZeroId.selector);
        ledger.createFundingRound(bytes32(0), MUNI, CAP, startsAt, endsAt);
        vm.expectRevert(BaladiyaTrustLedger.ZeroAmount.selector);
        ledger.createFundingRound(ROUND, MUNI, 0, startsAt, endsAt);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.InvalidWindow.selector, endsAt, startsAt));
        ledger.createFundingRound(ROUND, MUNI, CAP, endsAt, startsAt);
        ledger.createFundingRound(ROUND, MUNI, CAP, startsAt, endsAt);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.RoundAlreadyExists.selector, ROUND));
        ledger.createFundingRound(ROUND, MUNI, CAP, startsAt, endsAt);
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ projects (3, 4, 10, 12)
    function test_RegisterProjectWithinRoundBudget() public {
        _project();
        BaladiyaTrustLedger.Project memory p = ledger.getProject(PROJECT);
        assertEq(p.roundId, ROUND);
        assertEq(p.municipalityId, MUNI);
        assertEq(p.allocation, ALLOCATION);
        assertEq(uint8(p.status), uint8(BaladiyaTrustLedger.ProjectStatus.Active));
        assertEq(ledger.getFundingRound(ROUND).allocated, ALLOCATION);
    }

    function test_RevertWhen_ProjectRegistrationIsInvalid() public {
        _project();
        vm.startPrank(treasury);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.ProjectAlreadyExists.selector, PROJECT));
        ledger.registerProject(PROJECT, ROUND, 1, bytes32(0));
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.RoundNotFound.selector, bytes32(uint256(0xdead))));
        ledger.registerProject(bytes32(uint256(0x3002)), bytes32(uint256(0xdead)), 1, bytes32(0));
        vm.expectRevert(BaladiyaTrustLedger.ZeroAmount.selector);
        ledger.registerProject(bytes32(uint256(0x3002)), ROUND, 0, bytes32(0));
        vm.stopPrank();
    }

    function test_RevertWhen_ProjectExceedsRoundBudgetCap() public {
        _project();
        uint256 available = CAP - ALLOCATION;
        vm.expectRevert(
            abi.encodeWithSelector(BaladiyaTrustLedger.BudgetCapExceeded.selector, ROUND, available + 1, available)
        );
        vm.prank(treasury);
        ledger.registerProject(bytes32(uint256(0x3002)), ROUND, available + 1, bytes32(0));
    }

    function test_RevertWhen_RoundIsClosed() public {
        _round();
        vm.startPrank(treasury);
        ledger.closeFundingRound(ROUND);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.RoundClosed.selector, ROUND));
        ledger.registerProject(PROJECT, ROUND, ALLOCATION, bytes32(0));
        vm.stopPrank();
    }

    function test_ProjectStatusTransitions() public {
        _project();
        vm.startPrank(treasury);
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Suspended);
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Active);
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Completed);
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.InvalidStatusTransition.selector,
                PROJECT,
                BaladiyaTrustLedger.ProjectStatus.Completed,
                BaladiyaTrustLedger.ProjectStatus.Active
            )
        );
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Active); // completed is final
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ tranches (5, 6, 9, 13)
    function test_RegisterTranchesWithinAllocation() public {
        _project();
        vm.startPrank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 10_000_000);
        ledger.registerTranche(TRANCHE_2, PROJECT, MILESTONE_2, 15_000_000);
        vm.expectRevert(
            abi.encodeWithSelector(BaladiyaTrustLedger.AllocationExceeded.selector, PROJECT, 1, 0)
        );
        ledger.registerTranche(bytes32(uint256(0x5003)), PROJECT, MILESTONE_2, 1); // allocation fully planned
        vm.stopPrank();
        (, uint256 trancheTotal,,) = ledger.getProjectAllocation(PROJECT);
        assertEq(trancheTotal, ALLOCATION);
    }

    function test_ApproveTrancheByTreasury() public {
        _project();
        vm.prank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 10_000_000);
        vm.expectEmit(true, true, false, true);
        emit BaladiyaTrustLedger.TrancheApproved(TRANCHE_1, PROJECT, 9_000_000, treasury);
        vm.prank(treasury);
        ledger.approveTranche(TRANCHE_1, 9_000_000); // approving less than planned is allowed
        BaladiyaTrustLedger.Tranche memory t = ledger.getTranche(TRANCHE_1);
        assertEq(uint8(t.status), uint8(BaladiyaTrustLedger.TrancheStatus.Approved));
        assertEq(t.approvedAmount, 9_000_000);
    }

    function test_RevertWhen_UnauthorizedApprovesTranche() public {
        _project();
        vm.prank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 10_000_000);

        vm.expectRevert(_unauthorized(agent, ledger.TREASURY_ROLE())); // the AI agent can never approve
        vm.prank(agent);
        ledger.approveTranche(TRANCHE_1, 10_000_000);

        vm.expectRevert(_unauthorized(citizen, ledger.TREASURY_ROLE()));
        vm.prank(citizen);
        ledger.approveTranche(TRANCHE_1, 10_000_000);
    }

    function test_RevertWhen_ApprovedAmountAbovePlanned() public {
        _project();
        vm.startPrank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 10_000_000);
        vm.expectRevert(
            abi.encodeWithSelector(BaladiyaTrustLedger.ApprovedAmountTooHigh.selector, TRANCHE_1, 10_000_001, 10_000_000)
        );
        ledger.approveTranche(TRANCHE_1, 10_000_001);
        vm.stopPrank();
    }

    function test_RevertWhen_TrancheIsInvalid() public {
        _project();
        vm.startPrank(treasury);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.TrancheNotFound.selector, TRANCHE_1));
        ledger.approveTranche(TRANCHE_1, 1);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.ProjectNotFound.selector, bytes32(uint256(0xbad))));
        ledger.registerTranche(TRANCHE_1, bytes32(uint256(0xbad)), MILESTONE_1, 1);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 1);
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.TrancheAlreadyExists.selector, TRANCHE_1));
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 1);
        vm.stopPrank();
    }

    // ------------------------------------------------------------------ release (7, 8, 14)
    function test_ReleaseApprovedTrancheOnce() public {
        _approvedTranche(10_000_000);
        bytes32 settlementId = keccak256("idempotency-key-1");
        bytes32 commitment = keccak256("settlement-commitment-1");

        vm.expectEmit(true, true, true, true);
        emit BaladiyaTrustLedger.TrancheReleased(TRANCHE_1, PROJECT, settlementId, MILESTONE_1, 10_000_000, commitment, agent);
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, settlementId, commitment);

        (BaladiyaTrustLedger.TrancheStatus status, uint256 amount, bytes32 sid, bytes32 c, uint64 releasedAt) =
            ledger.getSettlementStatus(TRANCHE_1);
        assertEq(uint8(status), uint8(BaladiyaTrustLedger.TrancheStatus.Released));
        assertEq(amount, 10_000_000);
        assertEq(sid, settlementId);
        assertEq(c, commitment);
        assertEq(releasedAt, uint64(block.timestamp));

        (bool exists, bytes32 trancheId, bytes32 projectId, uint256 verifiedAmount,) = ledger.verifySettlement(commitment);
        assertTrue(exists);
        assertEq(trancheId, TRANCHE_1);
        assertEq(projectId, PROJECT);
        assertEq(verifiedAmount, 10_000_000);

        (,, uint256 released, uint256 remaining) = ledger.getProjectAllocation(PROJECT);
        assertEq(released, 10_000_000);
        assertEq(remaining, ALLOCATION - 10_000_000);
        assertEq(ledger.releasedTrancheCount(), 1);
    }

    function test_RevertWhen_TrancheReleasedTwice() public {
        _approvedTranche(10_000_000);
        vm.startPrank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("key-1"), keccak256("c-1"));
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.InvalidTrancheStatus.selector,
                TRANCHE_1,
                BaladiyaTrustLedger.TrancheStatus.Released,
                BaladiyaTrustLedger.TrancheStatus.Approved
            )
        );
        ledger.releaseTranche(TRANCHE_1, keccak256("key-2"), keccak256("c-2")); // even with fresh ids
        vm.stopPrank();
    }

    function test_RevertWhen_SettlementIdOrCommitmentReplayed() public {
        _approvedTranche(10_000_000);
        vm.startPrank(treasury);
        ledger.registerTranche(TRANCHE_2, PROJECT, MILESTONE_2, 5_000_000);
        ledger.approveTranche(TRANCHE_2, 5_000_000);
        vm.stopPrank();

        vm.startPrank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("key-1"), keccak256("c-1"));
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.SettlementAlreadyUsed.selector, keccak256("key-1")));
        ledger.releaseTranche(TRANCHE_2, keccak256("key-1"), keccak256("c-2")); // replayed idempotency key
        vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.CommitmentAlreadyUsed.selector, keccak256("c-1")));
        ledger.releaseTranche(TRANCHE_2, keccak256("key-2"), keccak256("c-1")); // replayed commitment
        vm.stopPrank();
    }

    function test_RevertWhen_ReleasingUnapprovedTranche() public {
        _project();
        vm.prank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, 10_000_000);
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.InvalidTrancheStatus.selector,
                TRANCHE_1,
                BaladiyaTrustLedger.TrancheStatus.Registered,
                BaladiyaTrustLedger.TrancheStatus.Approved
            )
        );
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));
    }

    function test_RevertWhen_UnauthorizedReleasesTranche() public {
        _approvedTranche(10_000_000);
        vm.expectRevert(_unauthorized(citizen, ledger.SETTLEMENT_AGENT_ROLE()));
        vm.prank(citizen);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));

        // Separation of duties: the approver (treasury) cannot also execute the release.
        vm.expectRevert(_unauthorized(treasury, ledger.SETTLEMENT_AGENT_ROLE()));
        vm.prank(treasury);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));
    }

    function test_RevertWhen_ProjectSuspendedBeforeRelease() public {
        _approvedTranche(10_000_000);
        vm.prank(treasury);
        ledger.setProjectStatus(PROJECT, BaladiyaTrustLedger.ProjectStatus.Suspended);
        vm.expectRevert(
            abi.encodeWithSelector(
                BaladiyaTrustLedger.ProjectNotActive.selector, PROJECT, BaladiyaTrustLedger.ProjectStatus.Suspended
            )
        );
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));
    }

    function test_RevokedAgentCannotRelease() public {
        _approvedTranche(10_000_000);
        bytes32 agentRole = ledger.SETTLEMENT_AGENT_ROLE();
        vm.prank(admin);
        ledger.revokeRole(agentRole, agent);
        vm.expectRevert(_unauthorized(agent, agentRole));
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));
    }

    // ------------------------------------------------------------------ emergency pause
    function test_PauseBlocksStateChanges() public {
        _approvedTranche(10_000_000);
        vm.prank(admin);
        ledger.pause();
        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));

        vm.expectRevert(_unauthorized(treasury, ledger.DEFAULT_ADMIN_ROLE()));
        vm.prank(treasury);
        ledger.unpause();

        vm.prank(admin);
        ledger.unpause();
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));
    }

    // ------------------------------------------------------------------ fuzzing: budget invariants
    /// @notice For any two project allocations, the round never allocates more than its cap.
    function testFuzz_RoundNeverExceedsBudgetCap(uint256 a, uint256 b) public {
        a = bound(a, 1, CAP);
        b = bound(b, 1, CAP);
        _round();
        vm.startPrank(treasury);
        ledger.registerProject(bytes32(uint256(1)), ROUND, a, bytes32(0));
        if (a + b > CAP) {
            vm.expectRevert(abi.encodeWithSelector(BaladiyaTrustLedger.BudgetCapExceeded.selector, ROUND, b, CAP - a));
        }
        ledger.registerProject(bytes32(uint256(2)), ROUND, b, bytes32(0));
        vm.stopPrank();
        assertLe(ledger.getFundingRound(ROUND).allocated, CAP);
    }

    /// @notice For any approved amount, release never pays more than the project's allocation.
    function testFuzz_ReleaseNeverExceedsAllocation(uint256 planned, uint256 approved) public {
        planned = bound(planned, 1, ALLOCATION);
        approved = bound(approved, 1, planned);
        _project();
        vm.startPrank(treasury);
        ledger.registerTranche(TRANCHE_1, PROJECT, MILESTONE_1, planned);
        ledger.approveTranche(TRANCHE_1, approved);
        vm.stopPrank();
        vm.prank(agent);
        ledger.releaseTranche(TRANCHE_1, keccak256("k"), keccak256("c"));
        (uint256 allocation,, uint256 released,) = ledger.getProjectAllocation(PROJECT);
        assertEq(released, approved);
        assertLe(released, allocation);
    }

    // ------------------------------------------------------------------ credentials (kept; reworked in Phase 3)
    function test_CredentialIsSoulboundAndIssuerOnly() public {
        vm.expectRevert(_unauthorized(citizen, ledger.CREDENTIAL_ISSUER_ROLE()));
        vm.prank(citizen);
        ledger.issueCredential(keccak256("cred"), MUNI);

        vm.prank(treasury);
        ledger.issueCredential(keccak256("cred"), MUNI);
        vm.expectRevert(BaladiyaTrustLedger.SoulboundNonTransferable.selector);
        ledger.transferCredential(keccak256("cred"), citizen);
    }
}
