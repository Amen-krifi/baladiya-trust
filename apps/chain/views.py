"""REST endpoints for the blockchain layer (Person C), used by the dashboard.

Every endpoint calls the services in apps/chain/services.py; nothing here talks to the chain directly.
The services module (and web3) is imported lazily, so the rest of the backend keeps working when the blockchain
stack is not installed. In that case, or when the node cannot be reached, these endpoints answer HTTP 503 with
an honest message instead of pretending anything happened.

  POST /api/v1/chain/credentials/                  NATIONAL_ADMIN  issue a residency credential to a citizen
  GET  /api/v1/chain/credentials/mine/             citizen         own credential status (database + chain)
  POST /api/v1/chain/participate/                  citizen         support a proposal (rules + on-chain nullifier)
  POST /api/v1/chain/settlements/                  auditor/admin   settle a human-approved tranche on-chain
  GET  /api/v1/chain/settlements/<id>/verify/      any signed-in   re-check a settlement against the chain
"""

import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import exceptions, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsHumanApprover, IsNationalAdmin, user_can_access_municipality

UNAVAILABLE = "The blockchain service is unavailable"


class ChainServiceUnavailable(exceptions.APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = UNAVAILABLE + "."
    default_code = "chain_unavailable"


def _services():
    """apps.chain.services, or a 503 if the blockchain stack (web3, eth-abi...) is not installed."""
    try:
        from apps.chain import services
    except ImportError as exc:
        raise ChainServiceUnavailable(f"{UNAVAILABLE}: the blockchain libraries are not installed ({exc.name}).")
    return services


def _call(func, *args, **kwargs):
    """Run a chain service; turn its failures into honest HTTP answers."""
    services = _services()
    from blockchain import ChainUnavailableError, ContractRevertError, LedgerError

    try:
        return func(*args, **kwargs)
    except services.IntegrationError as exc:
        raise exceptions.ValidationError({"detail": str(exc)})
    except ContractRevertError as exc:  # the contract itself refused (nothing was changed)
        raise exceptions.ValidationError({"detail": f"Refused by the smart contract: {exc}"})
    except ChainUnavailableError as exc:
        raise ChainServiceUnavailable(f"{UNAVAILABLE}: {exc}")
    except LedgerError as exc:
        raise ChainServiceUnavailable(f"{UNAVAILABLE}: {exc.__class__.__name__}: {exc}")
    except Exception as exc:  # misconfiguration (no RPC URL, no contract address, wrong chain id...)
        if exc.__class__.__name__ in ("ImproperlyConfigured", "LedgerConfigError", "ConnectionError"):
            raise ChainServiceUnavailable(f"{UNAVAILABLE}: {exc}")
        raise


def _settlement_payload(settlement):
    from apps.api.serializers import SettlementRecordSerializer

    settlement.refresh_from_db()
    return SettlementRecordSerializer(settlement).data


# ---------------------------------------------------------------- residency credentials
class CredentialIssueSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    verifier_reference = serializers.CharField(min_length=3, max_length=255)


class CredentialIssueView(APIView):
    """A national admin, after checking residency OFF-chain, issues the citizen a credential (commitment only)."""

    permission_classes = [IsNationalAdmin]

    def post(self, request):
        data = CredentialIssueSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        citizen = get_user_model().objects.filter(username=data.validated_data["username"]).first()
        if citizen is None:
            raise exceptions.ValidationError({"username": "No account with this username."})
        if citizen.role != UserRole.COOP_MEMBER or citizen.municipality is None:
            raise exceptions.ValidationError({"username": "Only citizen accounts tied to a municipality can get one."})
        services = _services()
        credential = _call(services.issue_residency_credential, citizen, citizen.municipality, request.user,
                           data.validated_data["verifier_reference"])
        return Response({"credential_id": str(credential.id), "username": citizen.username,
                         "municipality": citizen.municipality.name, "status": credential.status,
                         "commitment": credential.credential_commitment_hash,
                         "expires_at": credential.expires_at.isoformat()}, status=status.HTTP_201_CREATED)


class MyCredentialView(APIView):
    """The signed-in citizen's credential, checked in the database AND on-chain."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        if user.role != UserRole.COOP_MEMBER or user.municipality is None:
            return Response({"eligible": False, "reason": "NOT_A_CITIZEN", "credential_id": None})
        services = _services()
        return Response(_call(services.verify_residency, user, user.municipality))


# ---------------------------------------------------------------- participation
class ParticipateSerializer(serializers.Serializer):
    funding_round_id = serializers.UUIDField()
    proposal_id = serializers.UUIDField()
    amount_tnd = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    idempotency_key = serializers.CharField(max_length=128, required=False)


class ParticipateView(APIView):
    """A citizen supports a proposal of an OPEN round with money (counted by quadratic funding)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from apps.api.serializers import ContributionSerializer
        from apps.budgeting.models import FundingRound, Proposal

        data = ParticipateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        funding_round = FundingRound.objects.select_related("municipality").filter(id=v["funding_round_id"]).first()
        proposal = Proposal.objects.filter(id=v["proposal_id"]).first()
        if funding_round is None or proposal is None:
            raise exceptions.NotFound("Funding round or proposal not found.")
        if not user_can_access_municipality(request.user, funding_round.municipality_id):
            raise exceptions.PermissionDenied("You can only take part in your own municipality's rounds.")
        services = _services()
        key = v.get("idempotency_key") or f"dash-{request.user.id}-{proposal.id}-{uuid.uuid4()}"
        contribution = _call(services.participate, request.user, funding_round, proposal, v["amount_tnd"], key)
        return Response(ContributionSerializer(contribution).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- settlements
class SettleSerializer(serializers.Serializer):
    tranche_id = serializers.UUIDField()


class SettleTrancheView(APIView):
    """Send a human-approved tranche to the smart contract and store the verified receipt."""

    permission_classes = [IsHumanApprover]

    def post(self, request):
        from apps.works.models import Tranche

        data = SettleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tranche = (Tranche.objects.select_related("project__municipality", "milestone")
                   .filter(id=data.validated_data["tranche_id"]).first())
        if tranche is None:
            raise exceptions.NotFound("Tranche not found.")
        if not user_can_access_municipality(request.user, tranche.project.municipality_id):
            raise exceptions.PermissionDenied("Cross-municipality settlement forbidden.")
        services = _services()
        approval = _call(services.latest_tranche_approval, tranche)
        settlement = _call(services.create_settlement_request, tranche, approval, request.user)
        settlement = _call(services.execute_settlement, settlement)
        return Response(_settlement_payload(settlement), status=status.HTTP_200_OK)


class VerifySettlementView(APIView):
    """Anyone signed in can re-check a settlement: recomputed commitment vs. the contract vs. the receipt."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, settlement_id):
        from apps.integrations.models import SettlementRecord

        settlement = SettlementRecord.objects.filter(id=settlement_id).first()
        if settlement is None:
            raise exceptions.NotFound("Settlement not found.")
        if not user_can_access_municipality(request.user, settlement.municipality_id):
            raise exceptions.PermissionDenied("This settlement belongs to another municipality.")
        services = _services()
        result = _call(services.verify_settlement_record, settlement)
        onchain = result.get("onchain") or {}
        return Response({
            "settlement_id": str(settlement.id),
            "consistent": bool(result.get("consistent")),
            "commitment_matches_evidence": bool(result.get("commitment_matches_evidence")),
            "found_on_chain": bool(onchain.get("exists")),
            "onchain_amount_tnd": str(onchain.get("amount_tnd")) if onchain.get("exists") else None,
            "transaction": result.get("transaction"),
        })
