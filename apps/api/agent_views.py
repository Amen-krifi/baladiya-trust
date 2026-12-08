"""Human-facing entry points to Person B's agent (agent/service.py).

  POST /api/v1/agent/run/     auditor/admin   urgent audit of a project (TRANCHE_RELEASE_REQUEST)
                                              or QF review of a round (FUNDING_ROUND_CLOSED)
  POST /api/v1/agent/ask/     any human user  send a Darja / Arabizi / French message (CITIZEN_PROPOSAL)
  POST /api/v1/agent/decide/  auditor/admin   approve / reject a run that waits for a human

The agent stack (LangGraph, LLM client) is imported lazily: if it is not installed the endpoints answer
503 with that reason instead of pretending. The agent only recommends; decide() enforces the human gate.
"""

from rest_framework import exceptions, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsHumanApprover, user_can_access_municipality
from apps.budgeting.models import FundingRound
from apps.works.models import WorkProject


class AgentUnavailable(exceptions.APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The AI agent service is unavailable."
    default_code = "agent_unavailable"


def _service():
    try:
        from agent import service
    except ImportError as exc:
        raise AgentUnavailable(f"The AI agent service is unavailable: its libraries are not installed "
                               f"({getattr(exc, 'name', exc)}).")
    return service


def _run(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except PermissionError as exc:
        raise exceptions.PermissionDenied(str(exc))
    except ValueError as exc:
        raise exceptions.ValidationError({"detail": str(exc)})
    except (ConnectionError, TimeoutError, OSError) as exc:
        raise AgentUnavailable(f"The AI agent service is unavailable: {exc}")


class RunSerializer(serializers.Serializer):
    trigger_type = serializers.ChoiceField(choices=("TRANCHE_RELEASE_REQUEST", "FUNDING_ROUND_CLOSED"))
    target_id = serializers.UUIDField()


class AgentRunView(APIView):
    permission_classes = [IsHumanApprover]

    def post(self, request):
        s = RunSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        trig, target = s.validated_data["trigger_type"], s.validated_data["target_id"]
        model = WorkProject if trig == "TRANCHE_RELEASE_REQUEST" else FundingRound
        obj = model.objects.select_related("municipality").filter(id=target).first()
        if obj is None:
            raise exceptions.NotFound("Target not found.")
        if not user_can_access_municipality(request.user, obj.municipality_id):
            raise exceptions.PermissionDenied("This target belongs to another municipality.")
        service = _service()
        result = _run(service.run_agent, trig, str(target), obj.municipality.code)
        return Response(result, status=status.HTTP_201_CREATED)


class AskSerializer(serializers.Serializer):
    text = serializers.CharField(min_length=3, max_length=2000)


class AgentAskView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if request.user.role == UserRole.AGENT_SERVICE:
            raise exceptions.PermissionDenied("Service accounts cannot use the assistant.")
        s = AskSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        muni = request.user.municipality
        if muni is None:
            raise exceptions.ValidationError({"detail": "Your account has no municipality, so the assistant "
                                                        "does not know which municipality to answer for."})
        service = _service()
        return Response(_run(service.run_agent, "CITIZEN_PROPOSAL", None, muni.code,
                             citizen_text=s.validated_data["text"]))


class DecideSerializer(serializers.Serializer):
    thread_id = serializers.CharField(max_length=128)
    decision = serializers.ChoiceField(choices=("APPROVED", "REJECTED"))
    reason = serializers.CharField(min_length=3)
    approved_amount_tnd = serializers.DecimalField(max_digits=14, decimal_places=3, required=False)


class AgentDecideView(APIView):
    permission_classes = [IsHumanApprover]

    def post(self, request):
        from apps.integrations.models import AgentExecution

        s = DecideSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        execution = AgentExecution.objects.filter(thread_id=v["thread_id"]).order_by("started_at").first()
        if execution is None:
            raise exceptions.NotFound("Agent run not found.")
        if not user_can_access_municipality(request.user, execution.municipality_id):
            raise exceptions.PermissionDenied("This run belongs to another municipality.")
        if execution.status != "WAITING_HUMAN":
            raise exceptions.ValidationError({"detail": f"This run is no longer waiting for a decision "
                                                        f"(status {execution.status})."})
        service = _service()
        return Response(_run(service.decide, v["thread_id"], request.user, v["decision"], v["reason"],
                             v.get("approved_amount_tnd")))


class AgentStatusView(APIView):
    """GET /api/v1/agent/status/ — is the agent stack installed, and which LLM mode is configured.

    Never returns keys or URLs: only the provider name, or "offline" when no LLM is configured
    (the agent then plans with its deterministic rules)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        import importlib.util

        available = all(importlib.util.find_spec(m) is not None for m in ("langgraph", "langchain_core"))
        provider = "none"
        if importlib.util.find_spec("dotenv") is not None:
            from agent.llm import configured_provider

            provider = configured_provider()
        return Response({"agent_available": available,
                         "llm_provider": provider if provider in ("groq", "ollama") else "offline",
                         "offline_mode": provider not in ("groq", "ollama")})
