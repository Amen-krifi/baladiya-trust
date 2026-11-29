// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {Test} from "forge-std/Test.sol";
import {BaladiyaTrustLedger} from "../src/BaladiyaTrustLedger.sol";

/// @notice Phase 1 smoke tests: prove the Foundry toolchain works against the existing contract.
///         The full A.17 / A.18 test suite is written in Phase 4.
contract BaladiyaTrustLedgerSmokeTest is Test {
    BaladiyaTrustLedger internal ledger;

    // Named test actors (Foundry derives deterministic addresses from the labels).
    address internal treasury = makeAddr("treasury");
    address internal agent = makeAddr("agent");
    address internal citizen = makeAddr("citizen");

    bytes32 internal constant PROJECT = keccak256("baladiya-project:demo");
    uint256 internal constant BUDGET = 25_000_000; // 25,000 TND expressed in millimes

    function setUp() public {
        vm.prank(treasury); // next call is sent "from" the treasury -> treasury becomes owner
        ledger = new BaladiyaTrustLedger();
        vm.prank(treasury);
        ledger.setSettlementAgent(agent, true);
        vm.prank(treasury);
        ledger.registerProject(PROJECT, BUDGET, keccak256("project-commitment"), "Tunis");
    }

    function test_DeployerIsTreasuryOwner() public view {
        assertEq(ledger.owner(), treasury);
        assertTrue(ledger.settlementAgents(agent));
        assertEq(ledger.remainingBudget(PROJECT), BUDGET);
    }

    function test_ApprovedTrancheCanBeSettledOnceByAgent() public {
        bytes32 commitment = keccak256("settlement-commitment-1");
        vm.prank(treasury);
        ledger.approveTranche(PROJECT, 1, 5_000_000);

        vm.expectEmit(true, true, false, true);
        emit BaladiyaTrustLedger.TrancheSettled(commitment, PROJECT, 1, 5_000_000, "thread-1", block.timestamp);
        vm.prank(agent);
        ledger.settleTranche(PROJECT, 1, 5_000_000, commitment, "thread-1");

        (bool exists,,, uint256 amount,) = ledger.verifySettlement(commitment);
        assertTrue(exists);
        assertEq(amount, 5_000_000);
        assertEq(ledger.remainingBudget(PROJECT), BUDGET - 5_000_000);

        vm.prank(agent);
        vm.expectRevert(bytes("Commitment already anchored"));
        ledger.settleTranche(PROJECT, 1, 5_000_000, commitment, "thread-1");
    }

    function test_CitizenCannotRegisterProjectOrSettle() public {
        vm.prank(citizen);
        vm.expectRevert(bytes("Only municipal treasury"));
        ledger.registerProject(keccak256("other"), 1, bytes32(0), "Tunis");

        vm.prank(citizen);
        vm.expectRevert(bytes("Not an authorized settlement agent"));
        ledger.settleTranche(PROJECT, 1, 1, keccak256("x"), "t");
    }

    function test_AgentCannotSettleWithoutTreasuryApproval() public {
        vm.prank(agent);
        vm.expectRevert(bytes("Tranche not approved by treasury"));
        ledger.settleTranche(PROJECT, 2, 1_000_000, keccak256("unapproved"), "t");
    }
}
