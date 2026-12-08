"""post_save receivers that turn domain changes into notifications.

The previous status is read in pre_save so only real transitions notify (no duplicates on re-saves).
"""

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from apps.budgeting.models import Contribution, FundingRound, Proposal
from apps.governance.models import ApprovalRecord
from apps.integrations.models import AgentExecution, OnChainReceipt, SettlementRecord
from apps.notifications.services import citizens, notify, reviewers
from apps.works.models import AnomalyEvent, Inspection, Tranche, WorkProject

TRACKED = (Proposal, FundingRound, WorkProject, Tranche, AgentExecution, SettlementRecord, OnChainReceipt)
STATUS_FIELD = {Tranche: "approval_status", OnChainReceipt: "confirmation_status"}


def _status(instance):
    return getattr(instance, STATUS_FIELD.get(type(instance), "status"), None)


@receiver(pre_save)
def remember_old_status(sender, instance, raw=False, **kwargs):
    if raw or sender not in TRACKED:
        return
    old = None
    if instance.pk:
        old = sender.objects.filter(pk=instance.pk).values_list(
            STATUS_FIELD.get(sender, "status"), flat=True).first()
    instance._old_status = old


def _changed(instance, created):
    new = _status(instance)
    return (created or getattr(instance, "_old_status", None) != new), new


def _money(value):
    return f"{value:,.3f} TND" if value is not None else ""


@receiver(post_save, sender=Proposal)
def on_proposal(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created:
        notify(reviewers(instance.municipality_id), "PROPOSAL_CREATED", f"New proposal: {instance.title}",
               "A citizen submitted a proposal that waits for review.", "INFO",
               instance.municipality_id, "PROPOSAL", instance.id)
        return
    changed, new = _changed(instance, created)
    if changed and instance.submitter_id:
        notify([instance.submitter], "PROPOSAL_STATUS", f"Your proposal is now {new.replace('_', ' ').lower()}",
               f"“{instance.title}” moved to {new}.", "INFO", instance.municipality_id, "PROPOSAL", instance.id)


@receiver(post_save, sender=Contribution)
def on_contribution(sender, instance, created, raw=False, **kwargs):
    if raw or not created:
        return
    notify([instance.participant], "CONTRIBUTION", "Contribution recorded",
           f"{_money(instance.amount_tnd)} recorded with eligibility {instance.eligibility_status}.",
           "INFO" if instance.eligibility_status == "ELIGIBLE" else "WARNING",
           instance.funding_round.municipality_id, "CONTRIBUTION", instance.id)


@receiver(post_save, sender=FundingRound)
def on_round(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changed, new = _changed(instance, created)
    if not changed or new not in ("OPEN", "CLOSED"):
        return
    kind = "ROUND_OPENED" if new == "OPEN" else "ROUND_CLOSED"
    who = list(citizens(instance.municipality_id)) + list(reviewers(instance.municipality_id))
    notify(who, kind, f"Funding round {new.lower()}: {instance.title}",
           f"Matching pool {_money(instance.matching_pool_tnd)}.", "INFO",
           instance.municipality_id, "FUNDING_ROUND", instance.id)


@receiver(post_save, sender=AnomalyEvent)
def on_anomaly(sender, instance, created, raw=False, **kwargs):
    if raw or not created or instance.severity not in ("HIGH", "CRITICAL"):
        return
    notify(reviewers(instance.municipality_id), "CRITICAL_ANOMALY",
           f"{instance.severity.title()} anomaly: {instance.anomaly_type}", instance.explanation[:500],
           "CRITICAL" if instance.severity == "CRITICAL" else "WARNING",
           instance.municipality_id, "ANOMALY", instance.id)


@receiver(post_save, sender=WorkProject)
def on_project(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changed, new = _changed(instance, created)
    if changed and not created and new == "SUSPENDED":
        notify(reviewers(instance.municipality_id), "PROJECT_FROZEN", f"Project frozen: {instance.title}",
               "The project was suspended; its payments are on hold.", "CRITICAL",
               instance.municipality_id, "WORK_PROJECT", instance.id)


@receiver(post_save, sender=Inspection)
def on_inspection(sender, instance, created, raw=False, **kwargs):
    if raw or not created:
        return
    where = "inside" if instance.within_worksite_radius else "OUTSIDE"
    notify(reviewers(instance.municipality_id).filter(role="REGIONAL_AUDITOR"), "INSPECTION",
           f"Inspection submitted: {instance.project.title}",
           f"{instance.progress_percentage}% progress, taken {where} the worksite radius.",
           "INFO" if instance.within_worksite_radius else "WARNING",
           instance.municipality_id, "INSPECTION", instance.id)


@receiver(post_save, sender=Tranche)
def on_tranche(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changed, new = _changed(instance, created)
    if changed and new == "PENDING_APPROVAL":
        notify(reviewers(instance.project.municipality_id), "APPROVAL_REQUIRED",
               f"Payment waiting for approval: {instance.project.title}",
               f"Tranche of {_money(instance.amount_tnd)} needs a human decision.", "WARNING",
               instance.project.municipality_id, "TRANCHE", instance.id)


@receiver(post_save, sender=AgentExecution)
def on_agent(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changed, new = _changed(instance, created)
    if changed and new == "WAITING_HUMAN" and instance.municipality_id:
        summary = (instance.recommendation or {}).get("summary", "")
        notify(reviewers(instance.municipality_id), "APPROVAL_REQUIRED",
               f"AI recommendation waiting for a decision ({instance.trigger_type})", str(summary)[:500],
               "WARNING", instance.municipality_id, "AGENT_EXECUTION", instance.thread_id)


@receiver(post_save, sender=ApprovalRecord)
def on_approval(sender, instance, created, raw=False, **kwargs):
    if raw or not created:
        return
    others = reviewers(instance.municipality_id).exclude(pk=instance.approver_id)
    notify(others, "APPROVAL_DONE", f"{instance.target_type.title()} {instance.decision.lower()}",
           f"Decision recorded by {instance.approver.username}: {instance.reason[:300]}", "INFO",
           instance.municipality_id, instance.target_type, instance.target_id)


@receiver(post_save, sender=SettlementRecord)
def on_settlement(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changed, new = _changed(instance, created)
    if not changed:
        return
    if new == "SETTLEMENT_CONFIRMED":
        notify(reviewers(instance.municipality_id), "SETTLEMENT_DONE",
               f"Settlement confirmed on-chain: {instance.project.title}",
               f"{_money(instance.approved_amount_tnd)} settled.", "INFO",
               instance.municipality_id, "SETTLEMENT", instance.id)
    elif new in ("SETTLEMENT_FAILED", "SETTLEMENT_REVERTED", "CHAIN_UNAVAILABLE"):
        notify(reviewers(instance.municipality_id), "CHAIN_FAILURE",
               f"Settlement not confirmed ({new.replace('_', ' ').lower()}): {instance.project.title}",
               "Nothing was paid; the settlement can be retried once the cause is fixed.", "CRITICAL",
               instance.municipality_id, "SETTLEMENT", instance.id)


@receiver(post_save, sender=OnChainReceipt)
def on_receipt(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    changed, new = _changed(instance, created)
    if changed and new in ("FAILED", "REVERTED"):
        muni = instance.settlement.municipality_id
        notify(reviewers(muni), "CHAIN_FAILURE", f"Blockchain receipt {new.lower()}",
               f"Transaction {instance.transaction_hash[:18]}… could not be verified.", "CRITICAL",
               muni, "SETTLEMENT", instance.settlement_id)
