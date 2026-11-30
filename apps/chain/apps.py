from django.apps import AppConfig


class ChainConfig(AppConfig):
    """Blockchain integration (Person C). No models of its own: it works on Person A's models
    (integrations.SettlementRecord / OnChainReceipt, works.Tranche, governance.ResidencyCredentialRef,
    budgeting.Contribution) through the services in apps/chain/services.py."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.chain"
    verbose_name = "Blockchain integration"
