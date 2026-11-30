// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {BaladiyaTrustLedger} from "../src/BaladiyaTrustLedger.sol";

/// @notice Deploys BaladiyaTrustLedger and assigns its operational roles.
/// Role addresses come from environment variables (never hardcoded):
///   LEDGER_ADMIN     DEFAULT_ADMIN_ROLE (role management, emergency pause)
///   LEDGER_TREASURY  TREASURY_ROLE + CREDENTIAL_ISSUER_ROLE
///   LEDGER_AGENT     SETTLEMENT_AGENT_ROLE (backend AGENT_SERVICE key)
///   LEDGER_RELAYER   PARTICIPATION_RELAYER_ROLE (optional, defaults to LEDGER_AGENT)
/// The deployer must be LEDGER_ADMIN so it can grant the agent and relayer roles in the same run.
/// Writes contracts/deployments/<chainid>.json (address, roles, block) for the Web3.py service.
///
/// Local Anvil (accounts are unlocked, so no private key is needed):
///   forge script contracts/script/Deploy.s.sol --rpc-url http://127.0.0.1:8545 --broadcast --unlocked --sender $env:LEDGER_ADMIN
contract Deploy is Script {
    function run() external returns (BaladiyaTrustLedger ledger) {
        address admin = vm.envAddress("LEDGER_ADMIN");
        address treasury = vm.envAddress("LEDGER_TREASURY");
        address agent = vm.envAddress("LEDGER_AGENT");
        address relayer = vm.envOr("LEDGER_RELAYER", agent);
        require(agent != treasury, "Separation of duties: agent and treasury must differ");

        vm.startBroadcast(admin);
        ledger = new BaladiyaTrustLedger(admin, treasury);
        ledger.grantRole(ledger.SETTLEMENT_AGENT_ROLE(), agent);
        ledger.grantRole(ledger.PARTICIPATION_RELAYER_ROLE(), relayer);
        vm.stopBroadcast();

        string memory key = "deployment";
        vm.serializeString(key, "contract", "BaladiyaTrustLedger");
        vm.serializeUint(key, "chainId", block.chainid);
        vm.serializeUint(key, "blockNumber", block.number);
        vm.serializeAddress(key, "admin", admin);
        vm.serializeAddress(key, "treasury", treasury);
        vm.serializeAddress(key, "settlementAgent", agent);
        vm.serializeAddress(key, "participationRelayer", relayer);
        string memory json = vm.serializeAddress(key, "address", address(ledger));
        string memory path = string.concat(vm.projectRoot(), "/contracts/deployments/", vm.toString(block.chainid), ".json");
        vm.writeJson(json, path);

        console.log("BaladiyaTrustLedger deployed at", address(ledger));
        console.log("Deployment written to", path);
    }
}
