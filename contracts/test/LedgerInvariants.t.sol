// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test} from "forge-std/Test.sol";
import {BaladiyaTrustLedger} from "../src/BaladiyaTrustLedger.sol";

/// @notice Drives the ledger with random sequences of legitimate AND malicious calls.
///         Foundry calls these functions in random order with random arguments (stateful fuzzing).
contract LedgerHandler is Test {
    BaladiyaTrustLedger public ledger;
    address public treasury;
    address public agent;
    address public attacker = address(0xBAD);

    bytes32[] public rounds;
    bytes32[] public projects;
    bytes32[] public tranches;

    // Ghost variables: what the test believes must be true, tracked independently of the contract.
    uint256 public ghostReleasedCount;
    mapping(bytes32 => uint256) public ghostReleasedPerProject;
    uint256 public ghostUnauthorizedSuccesses; // must stay 0
    uint256 internal nonce;

    constructor(BaladiyaTrustLedger _ledger, address _treasury, address _agent) {
        ledger = _ledger;
        treasury = _treasury;
        agent = _agent;
    }

    function _id(string memory tag) internal returns (bytes32) {
        return keccak256(abi.encode(tag, ++nonce));
    }

    function _pick(bytes32[] storage list, uint256 seed) internal view returns (bytes32) {
        return list.length == 0 ? bytes32(0) : list[seed % list.length];
    }

    // ------------------------------------------------------------------ legitimate actions
    function createRound(uint256 cap) external {
        cap = bound(cap, 1, 1_000_000_000);
        bytes32 id = _id("round");
        vm.prank(treasury);
        ledger.createFundingRound(id, keccak256("muni"), cap, uint64(block.timestamp), uint64(block.timestamp + 30 days));
        rounds.push(id);
    }

    function registerProject(uint256 roundSeed, uint256 allocation) external {
        bytes32 roundId = _pick(rounds, roundSeed);
        if (roundId == bytes32(0)) return;
        BaladiyaTrustLedger.FundingRound memory r = ledger.getFundingRound(roundId);
        if (r.closed || r.allocated == r.budgetCap) return;
        allocation = bound(allocation, 1, r.budgetCap - r.allocated);
        bytes32 id = _id("project");
        vm.prank(treasury);
        ledger.registerProject(id, roundId, allocation, bytes32(0));
        projects.push(id);
    }

    function registerTranche(uint256 projectSeed, uint256 amount) external {
        bytes32 projectId = _pick(projects, projectSeed);
        if (projectId == bytes32(0)) return;
        BaladiyaTrustLedger.Project memory p = ledger.getProject(projectId);
        if (p.status != BaladiyaTrustLedger.ProjectStatus.Active || p.trancheTotal == p.allocation) return;
        amount = bound(amount, 1, p.allocation - p.trancheTotal);
        bytes32 id = _id("tranche");
        vm.prank(treasury);
        ledger.registerTranche(id, projectId, _id("milestone"), amount);
        tranches.push(id);
    }

    function approveTranche(uint256 trancheSeed, uint256 approved) external {
        bytes32 id = _pick(tranches, trancheSeed);
        if (id == bytes32(0)) return;
        BaladiyaTrustLedger.Tranche memory t = ledger.getTranche(id);
        if (t.status != BaladiyaTrustLedger.TrancheStatus.Registered) return;
        if (ledger.getProject(t.projectId).status != BaladiyaTrustLedger.ProjectStatus.Active) return;
        approved = bound(approved, 1, t.amount);
        vm.prank(treasury);
        ledger.approveTranche(id, approved);
    }

    function releaseTranche(uint256 trancheSeed) external {
        bytes32 id = _pick(tranches, trancheSeed);
        if (id == bytes32(0)) return;
        BaladiyaTrustLedger.Tranche memory t = ledger.getTranche(id);
        vm.prank(agent);
        try ledger.releaseTranche(id, _id("settlement"), _id("commitment")) {
            // Must only succeed for an Approved tranche of an Active project.
            assertEq(uint8(t.status), uint8(BaladiyaTrustLedger.TrancheStatus.Approved));
            ghostReleasedCount += 1;
            ghostReleasedPerProject[t.projectId] += t.approvedAmount;
        } catch {}
    }

    function suspendOrResume(uint256 projectSeed, bool suspend) external {
        bytes32 id = _pick(projects, projectSeed);
        if (id == bytes32(0)) return;
        BaladiyaTrustLedger.ProjectStatus target =
            suspend ? BaladiyaTrustLedger.ProjectStatus.Suspended : BaladiyaTrustLedger.ProjectStatus.Active;
        vm.prank(treasury);
        try ledger.setProjectStatus(id, target) {} catch {}
    }

    // ------------------------------------------------------------------ malicious actions (must always fail)
    function attackerReleases(uint256 trancheSeed) external {
        bytes32 id = _pick(tranches, trancheSeed);
        vm.prank(attacker);
        try ledger.releaseTranche(id, _id("s"), _id("c")) {
            ghostUnauthorizedSuccesses += 1;
        } catch {}
    }

    function agentApproves(uint256 trancheSeed) external {
        bytes32 id = _pick(tranches, trancheSeed);
        vm.prank(agent); // the AI agent's key must never be able to approve
        try ledger.approveTranche(id, 1) {
            ghostUnauthorizedSuccesses += 1;
        } catch {}
    }

    function treasuryReleases(uint256 trancheSeed) external {
        bytes32 id = _pick(tranches, trancheSeed);
        vm.prank(treasury); // separation of duties: approver cannot execute payments
        try ledger.releaseTranche(id, _id("s"), _id("c")) {
            ghostUnauthorizedSuccesses += 1;
        } catch {}
    }

    function replayRelease(uint256 trancheSeed) external {
        bytes32 id = _pick(tranches, trancheSeed);
        if (id == bytes32(0)) return;
        BaladiyaTrustLedger.Tranche memory t = ledger.getTranche(id);
        if (t.status != BaladiyaTrustLedger.TrancheStatus.Released) return;
        vm.prank(agent);
        try ledger.releaseTranche(id, _id("s"), _id("c")) {
            ghostUnauthorizedSuccesses += 1; // a released tranche paid twice
        } catch {}
    }

    // ------------------------------------------------------------------ views for invariants
    function roundCount() external view returns (uint256) {
        return rounds.length;
    }

    function projectCount() external view returns (uint256) {
        return projects.length;
    }

    function trancheCount() external view returns (uint256) {
        return tranches.length;
    }
}

/// @notice Properties that must hold after ANY sequence of handler calls.
contract LedgerInvariantsTest is Test {
    BaladiyaTrustLedger internal ledger;
    LedgerHandler internal handler;

    function setUp() public {
        address admin = makeAddr("admin");
        address treasury = makeAddr("treasury");
        address agent = makeAddr("agent");
        ledger = new BaladiyaTrustLedger(admin, treasury);
        bytes32 agentRole = ledger.SETTLEMENT_AGENT_ROLE();
        vm.prank(admin);
        ledger.grantRole(agentRole, agent);
        handler = new LedgerHandler(ledger, treasury, agent);
        targetContract(address(handler));
    }

    /// Unauthorized callers, the agent approving, the treasury paying, or a second payment never succeed.
    function invariant_NoUnauthorizedOrDuplicatePayment() public view {
        assertEq(handler.ghostUnauthorizedSuccesses(), 0);
    }

    /// A round never allocates more than its budget cap.
    function invariant_RoundsNeverExceedBudgetCap() public view {
        for (uint256 i = 0; i < handler.roundCount(); i++) {
            BaladiyaTrustLedger.FundingRound memory r = ledger.getFundingRound(handler.rounds(i));
            assertLe(r.allocated, r.budgetCap);
        }
    }

    /// Planned tranches and paid amounts never exceed a project's allocation, and paid amounts match the ghost ledger.
    function invariant_ProjectsNeverOverpaid() public view {
        for (uint256 i = 0; i < handler.projectCount(); i++) {
            bytes32 id = handler.projects(i);
            (uint256 allocation, uint256 trancheTotal, uint256 released,) = ledger.getProjectAllocation(id);
            assertLe(trancheTotal, allocation);
            assertLe(released, trancheTotal);
            assertEq(released, handler.ghostReleasedPerProject(id));
        }
    }

    /// Every released tranche is reachable from its settlement id and commitment (public verifiability).
    function invariant_ReleasedTranchesAreVerifiable() public view {
        uint256 released;
        for (uint256 i = 0; i < handler.trancheCount(); i++) {
            bytes32 id = handler.tranches(i);
            BaladiyaTrustLedger.Tranche memory t = ledger.getTranche(id);
            if (t.status == BaladiyaTrustLedger.TrancheStatus.Released) {
                released += 1;
                assertEq(ledger.trancheOfSettlement(t.settlementId), id);
                (bool exists, bytes32 tid,, uint256 amount,) = ledger.verifySettlement(t.settlementCommitment);
                assertTrue(exists);
                assertEq(tid, id);
                assertEq(amount, t.approvedAmount);
            }
        }
        assertEq(released, ledger.releasedTrancheCount());
        assertEq(released, handler.ghostReleasedCount());
    }
}
