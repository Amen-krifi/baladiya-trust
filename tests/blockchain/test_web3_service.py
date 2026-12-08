"""Web3.py service tests against a real Anvil node (assignment checklist A.19)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import requests
from eth_account import Account
from web3 import Web3

from blockchain import (
    AbiError,
    ChainUnavailableError,
    ConfigurationError,
    ConfirmationStatus,
    ContractNotFoundError,
    ContractRevertError,
    DuplicateSettlementError,
    LedgerService,
    MissingRoleError,
    Role,
    TransactionNotFoundError,
    TransactionPendingError,
    WrongChainError,
)
from blockchain.config import DEFAULT_ABI_PATH, LedgerConfig
from blockchain.deploy import forge_binary, load_artifact
from blockchain.ids import settlement_id_from_key, to_hex32, uuid_to_bytes32

COMMITMENT = "0x" + "ab" * 32
ANVIL_MNEMONIC = "test test test test test test test test test test test junk"  # Anvil's public dev mnemonic


# ---------------------------------------------------------------------------------- connection & configuration
def test_connects_and_checks_network(ledger, deployment):
    info = ledger.network_info()
    assert info["chain_id"] == 31337
    assert info["contract_address"] == deployment["address"]
    assert ledger.conn.sender_for(Role.SETTLEMENT_AGENT)[0] == deployment["settlementAgent"]


def test_wrong_chain_id_is_rejected(anvil_url, deployment, tmp_path):
    with pytest.raises(WrongChainError) as err:
        LedgerService.from_config(LedgerConfig(rpc_url=anvil_url, expected_chain_id=1, contract_address=deployment["address"]))
    assert err.value.actual == 31337


def test_missing_contract_is_rejected(anvil_url, tmp_path):
    empty_address = Web3.to_checksum_address("0x" + "12" * 20)
    with pytest.raises(ContractNotFoundError):
        LedgerService.from_config(LedgerConfig(rpc_url=anvil_url, contract_address=empty_address, deployments_dir=tmp_path))


@pytest.mark.parametrize("content", ["not json", json.dumps([{"type": "function", "name": "foo"}])])
def test_incorrect_abi_is_rejected(anvil_url, deployment, tmp_path, content):
    bad = tmp_path / "bad_abi.json"
    bad.write_text(content)
    with pytest.raises(AbiError):
        LedgerService.from_config(LedgerConfig(rpc_url=anvil_url, abi_path=bad, contract_address=deployment["address"]))


def test_missing_abi_file_is_rejected(anvil_url, deployment, tmp_path):
    with pytest.raises(AbiError, match="not found"):
        LedgerService.from_config(LedgerConfig(rpc_url=anvil_url, abi_path=tmp_path / "nope.json",
                                               contract_address=deployment["address"]))


def test_committed_abi_matches_compiled_contract():
    try:
        forge_binary()
    except FileNotFoundError:
        pytest.skip("Foundry forge not installed (needed to compile the contract)")
    assert json.loads(DEFAULT_ABI_PATH.read_text(encoding="utf-8")) == load_artifact()[0]


def test_unreachable_node_raises_after_retries(tmp_path):
    cfg = LedgerConfig(rpc_url="http://127.0.0.1:9", rpc_retries=1, retry_backoff_seconds=0.01, deployments_dir=tmp_path)
    with pytest.raises(ChainUnavailableError, match="2 attempts"):
        LedgerService.from_config(cfg)


def test_unlocked_accounts_refused_outside_anvil():
    with pytest.raises(ConfigurationError):
        LedgerConfig(expected_chain_id=1, use_unlocked_accounts=True)


def test_config_repr_never_shows_private_keys():
    cfg = LedgerConfig(private_keys={Role.TREASURY: "0x" + "11" * 32})
    assert "11" * 32 not in repr(cfg)
    assert "TREASURY" in repr(cfg)


# ---------------------------------------------------------------------------------- recovery from failures
class FlakyProvider(Web3.HTTPProvider):
    """Fails the first `failures` requests, like a node restarting or a network glitch."""

    def __init__(self, url, failures):
        super().__init__(url)
        self.failures, self.calls = failures, 0

    def make_request(self, method, params):
        self.calls += 1
        if self.calls <= self.failures:
            raise requests.exceptions.ConnectionError("simulated network glitch")
        return super().make_request(method, params)


def test_recovers_from_temporary_connection_failure(config):
    provider = FlakyProvider(config.rpc_url, failures=2)
    service = LedgerService.from_config(config, provider=provider)
    assert service.network_info()["chain_id"] == 31337
    assert provider.calls > 2


# ---------------------------------------------------------------------------------- transaction lifecycle
def test_full_settlement_is_confirmed_with_decoded_event(ledger, funded_project):
    ids = funded_project
    approval = ledger.approve_tranche(ids["tranche1"], Decimal("10000"))
    assert approval.confirmed and approval.event_name == "TrancheApproved"

    result = ledger.release_tranche(ids["tranche1"], "settlement-key-1", COMMITMENT)
    assert result.confirmation_status is ConfirmationStatus.CONFIRMED
    assert result.transaction_status == 1 and result.block_number > 0
    assert result.event_name == "TrancheReleased"
    assert result.event_args["trancheId"] == to_hex32(uuid_to_bytes32(ids["tranche1"]))
    assert result.event_args["settlementId"] == to_hex32(settlement_id_from_key("settlement-key-1"))
    assert result.event_args["amount"] == 10_000_000  # millimes
    assert ledger.get_settlement_status(ids["tranche1"])["status"] == "RELEASED"
    assert ledger.get_project_allocation(ids["project"])["released_tnd"] == Decimal("10000.000")
    assert ledger.verify_settlement(COMMITMENT)["exists"]


def test_revert_is_decoded_and_nothing_is_sent(ledger, funded_project, w3, deployment):
    nonce_before = w3.eth.get_transaction_count(deployment["treasury"])
    with pytest.raises(ContractRevertError) as err:
        ledger.register_project(uuid.uuid4(), funded_project["round"], Decimal("90000"))  # only 75,000 left
    assert err.value.error_name == "BudgetCapExceeded"
    assert err.value.args_dict["requested"] == 90_000_000
    assert err.value.args_dict["available"] == 75_000_000
    assert w3.eth.get_transaction_count(deployment["treasury"]) == nonce_before  # simulation only


def test_unauthorized_operation_is_decoded(ledger, funded_project, deployment, monkeypatch):
    # Force the agent key to attempt an approval: the contract refuses (AccessControl).
    monkeypatch.setattr(ledger.conn, "sender_for", lambda role: (deployment["settlementAgent"], None))
    with pytest.raises(ContractRevertError) as err:
        ledger.approve_tranche(funded_project["tranche1"], Decimal("1"))
    assert err.value.error_name == "AccessControlUnauthorizedAccount"


def test_key_without_role_is_refused_before_sending(config, funded_project):
    Account.enable_unaudited_hdwallet_features()
    stranger = Account.from_mnemonic(ANVIL_MNEMONIC, account_path="m/44'/60'/0'/0/7")  # funded, but no role
    service = LedgerService.from_config(LedgerConfig(**{**config.__dict__, "use_unlocked_accounts": False,
                                                         "private_keys": {Role.TREASURY: stranger.key.hex()}}))
    with pytest.raises(MissingRoleError):
        service.close_funding_round(funded_project["round"])


def test_signs_with_private_key(config, funded_project, deployment):
    Account.enable_unaudited_hdwallet_features()
    treasury = Account.from_mnemonic(ANVIL_MNEMONIC, account_path="m/44'/60'/0'/0/1")
    assert treasury.address == deployment["treasury"]
    service = LedgerService.from_config(LedgerConfig(**{**config.__dict__, "use_unlocked_accounts": False,
                                                         "private_keys": {Role.TREASURY: treasury.key.hex()}}))
    result = service.approve_tranche(funded_project["tranche1"], Decimal("5000"))
    assert result.confirmed and result.sender == treasury.address


def test_duplicate_request_is_idempotent(ledger, funded_project):
    ledger.approve_tranche(funded_project["tranche1"], Decimal("10000"))
    first = ledger.release_tranche(funded_project["tranche1"], "same-key", COMMITMENT)
    again = ledger.release_tranche(funded_project["tranche1"], "same-key", COMMITMENT)
    assert again.idempotent_replay and again.confirmed
    assert again.tx_hash == first.tx_hash
    with pytest.raises(DuplicateSettlementError):
        ledger.release_tranche(funded_project["tranche1"], "different-key", "0x" + "cd" * 32)


def test_pending_transaction_then_confirmed(ledger, funded_project, w3):
    ledger.approve_tranche(funded_project["tranche1"], Decimal("10000"))
    w3.provider.make_request("evm_setAutomine", [False])
    try:
        ledger.conn.config.__dict__["tx_timeout_seconds"] = 0.5  # frozen dataclass: test-only override
        with pytest.raises(TransactionPendingError) as err:
            ledger.release_tranche(funded_project["tranche1"], "pending-key", COMMITMENT)
        tx_hash = err.value.tx_hash
        assert ledger.get_transaction_status(tx_hash) is ConfirmationStatus.PENDING
        w3.provider.make_request("evm_mine", [])
        assert ledger.verify_transaction(tx_hash, "TrancheReleased").confirmed
    finally:
        w3.provider.make_request("evm_setAutomine", [True])


def test_reverted_transaction_is_reported_as_reverted(ledger, funded_project, deployment, w3):
    # Bypass the service's simulation to force an on-chain revert (status 0).
    tx_hash = ledger.contract.functions.approveTranche(uuid_to_bytes32(funded_project["tranche1"]), 1).transact(
        {"from": deployment["settlementAgent"], "gas": 200_000})
    w3.eth.wait_for_transaction_receipt(tx_hash)
    result = ledger.verify_transaction(tx_hash.to_0x_hex())
    assert result.confirmation_status is ConfirmationStatus.REVERTED and result.transaction_status == 0


def test_invalid_receipts_are_not_confirmed(ledger, funded_project, deployment, w3):
    approval = ledger.approve_tranche(funded_project["tranche1"], Decimal("10000"))
    # Wrong event expected for this transaction.
    assert ledger.verify_transaction(approval.tx_hash, "TrancheReleased").confirmation_status is ConfirmationStatus.FAILED
    # A transaction that did not go to the ledger contract.
    transfer = w3.eth.send_transaction({"from": deployment["admin"], "to": deployment["treasury"], "value": 1})
    w3.eth.wait_for_transaction_receipt(transfer)
    assert ledger.verify_transaction(transfer.to_0x_hex()).confirmation_status is ConfirmationStatus.FAILED
    # A hash that does not exist.
    with pytest.raises(TransactionNotFoundError):
        ledger.verify_transaction("0x" + "00" * 32)


def test_receipt_maps_to_person_a_model_fields(ledger, funded_project):
    ledger.approve_tranche(funded_project["tranche1"], Decimal("10000"))
    result = ledger.release_tranche(funded_project["tranche1"], "k", COMMITMENT)
    fields = result.to_receipt_fields()
    assert set(fields) == {"network", "chain_id", "contract_address", "transaction_hash", "block_number",
                           "transaction_status", "event_name", "event_payload_summary", "confirmation_status"}
    assert fields["confirmation_status"] == "CONFIRMED"
    json.dumps(fields)  # JSONField-safe
    try:
        from apps.integrations.models import OnChainReceipt
    except Exception:  # Django not configured in this environment
        return
    model_fields = {f.name for f in OnChainReceipt._meta.get_fields()}
    assert set(fields) <= model_fields


def test_project_settlement_history(ledger, funded_project):
    ids = funded_project
    ledger.register_tranche(ids["tranche2"], ids["project"], ids["milestone2"], Decimal("15000"))
    ledger.approve_tranche(ids["tranche1"], Decimal("10000"))
    ledger.approve_tranche(ids["tranche2"], Decimal("14000.500"))
    ledger.release_tranche(ids["tranche1"], "k1", "0x" + "01" * 32)
    ledger.release_tranche(ids["tranche2"], "k2", "0x" + "02" * 32)
    history = ledger.get_project_settlement_history(ids["project"])
    assert [h["amount_tnd"] for h in history] == [Decimal("10000.000"), Decimal("14000.500")]
    assert history[0]["block_number"] < history[1]["block_number"]


# ---------------------------------------------------------------------------------- credentials & participation
def test_credential_and_participation_lifecycle(ledger, funded_project, w3):
    ids = funded_project
    commitment, nullifier = "0x" + "c1" * 32, "0x" + "e1" * 32
    expires = datetime.now(timezone.utc) + timedelta(days=365)
    assert ledger.issue_credential(commitment, ids["municipality"], expires).event_name == "CredentialIssued"
    assert ledger.credential_status(commitment) == "ACTIVE"
    assert ledger.is_credential_valid(commitment, ids["municipality"])
    assert not ledger.is_credential_valid(commitment, uuid.uuid4())  # other municipality

    assert ledger.record_participation(ids["round"], commitment, nullifier, ids["proposal"]).confirmed
    assert ledger.nullifier_used(ids["round"], nullifier)
    with pytest.raises(ContractRevertError) as err:
        ledger.record_participation(ids["round"], commitment, nullifier, ids["proposal"])  # replay
    assert err.value.error_name == "NullifierAlreadyUsed"

    ledger.revoke_credential(commitment)
    assert ledger.credential_status(commitment) == "REVOKED"


def test_expired_credential(ledger, funded_project, w3):
    commitment = "0x" + "c2" * 32
    ledger.issue_credential(commitment, funded_project["municipality"], datetime.now(timezone.utc) + timedelta(days=1))
    w3.provider.make_request("evm_increaseTime", [2 * 24 * 3600])
    w3.provider.make_request("evm_mine", [])
    assert ledger.credential_status(commitment) == "EXPIRED"
    with pytest.raises(ContractRevertError) as err:
        ledger.record_participation(funded_project["round"], commitment, "0x" + "e2" * 32, funded_project["proposal"])
    assert err.value.error_name in {"CredentialNotValid", "RoundNotOpen"}


def test_amount_validation_happens_before_any_rpc(ledger, funded_project):
    with pytest.raises(ConfigurationError):
        ledger.approve_tranche(funded_project["tranche1"], Decimal("0.0001"))  # below one millime
    with pytest.raises(ConfigurationError):
        ledger.create_funding_round(uuid.uuid4(), uuid.uuid4(), Decimal("10"), datetime.now(), datetime.now())  # naive
