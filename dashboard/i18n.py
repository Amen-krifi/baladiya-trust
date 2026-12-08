"""Central translation dictionary: French (default for staff), English, Arabic and Tunisian Darja.

t("key") returns the label in the session language; a missing Darja label falls back to Arabic, and any
missing label falls back to French, then to the key itself (so a forgotten key is visible, not a crash).
Citizen-written text (proposals, messages) is never translated: it is shown exactly as submitted.
"""

import streamlit as st

LANGS = {"fr": "Français", "en": "English", "ar": "العربية", "tn": "تونسي (Darja)"}
RTL = {"ar", "tn"}
FALLBACK = {"tn": "ar", "ar": "fr", "en": "fr"}

T = {
    # ---- brand / landing
    "brand": {"fr": "BALADIYA-TRUST", "en": "BALADIYA-TRUST", "ar": "بلدية-ترست"},
    "tagline": {"fr": "Gouvernance municipale transparente. Budget participatif. Travaux publics de confiance.",
                "en": "Transparent Municipal Governance. Participatory Budgeting. Trusted Public Works.",
                "ar": "حوكمة بلدية شفافة. ميزانية تشاركية. أشغال عمومية موثوقة.",
                "tn": "بلدية شفافة، ميزانية نقرّروها مع بعضنا، وخدمات عمومية نثقو فيها."},
    "intro": {"fr": "Les citoyens proposent et financent les projets de leur commune ; les auditeurs vérifient "
                    "les chantiers sur le terrain ; chaque paiement est approuvé par un humain, et seuls les règlements confirmés sont inscrits sur la blockchain.",
              "en": "Citizens propose and fund projects for their municipality; auditors check worksites in the field; "
                    "every payment is approved by a person, and only confirmed settlements are recorded on the blockchain.",
              "ar": "يقترح المواطنون مشاريع بلديتهم ويموّلونها؛ يتحقق المدققون من الأشغال ميدانيًا؛ "
                    "وكل دفعة يوافق عليها إنسان وتُسجَّل على سلسلة الكتل.",
              "tn": "تنجم تقترح مشاريع لبلديتك وتساهم فيها؛ المراقبين يثبّتو في الحضاير؛ وكل خلاص يوافق عليه "
                    "عبد ويتسجّل في البلوكتشين."},
    "feat_qf": {"fr": "Financement quadratique", "en": "Quadratic funding", "ar": "التمويل التربيعي"},
    "feat_qf_d": {"fr": "le nombre de soutiens compte plus que les gros montants",
                  "en": "many supporters count more than big wallets", "ar": "عدد الداعمين أهم من حجم المبالغ"},
    "feat_gps": {"fr": "Inspections géolocalisées", "en": "Geo-verified inspections", "ar": "تفقدات محددة جغرافيًا"},
    "feat_gps_d": {"fr": "chaque rapport est comparé au périmètre du chantier",
                   "en": "each report is checked against the worksite radius", "ar": "كل تقرير يُقارن بمحيط الورشة"},
    "feat_chain": {"fr": "Reçus vérifiables", "en": "Verifiable receipts", "ar": "إيصالات قابلة للتحقق"},
    "feat_chain_d": {"fr": "paiements réglés via un contrat intelligent",
                     "en": "payments settled through a smart contract", "ar": "مدفوعات عبر عقد ذكي"},
    "language": {"fr": "Langue", "en": "Language", "ar": "اللغة", "tn": "اللغة"},
    "backend_online": {"fr": "Serveur en ligne", "en": "Backend online", "ar": "الخادم متصل"},
    "backend_offline": {"fr": "Serveur hors ligne", "en": "Backend offline", "ar": "الخادم غير متصل"},
    # ---- auth
    "sign_in": {"fr": "Se connecter", "en": "Sign in", "ar": "تسجيل الدخول", "tn": "أدخل"},
    "create_account": {"fr": "Créer un compte", "en": "Create account", "ar": "إنشاء حساب", "tn": "اعمل حساب"},
    "forgot_password": {"fr": "Mot de passe oublié", "en": "Forgot password", "ar": "نسيت كلمة المرور",
                        "tn": "نسيت كلمة السر"},
    "username_or_email": {"fr": "Nom d'utilisateur ou e-mail", "en": "Username or email",
                          "ar": "اسم المستخدم أو البريد الإلكتروني"},
    "username": {"fr": "Nom d'utilisateur", "en": "Username", "ar": "اسم المستخدم"},
    "email": {"fr": "E-mail", "en": "Email", "ar": "البريد الإلكتروني"},
    "password": {"fr": "Mot de passe", "en": "Password", "ar": "كلمة المرور", "tn": "كلمة السر"},
    "confirm_password": {"fr": "Confirmer le mot de passe", "en": "Confirm password", "ar": "تأكيد كلمة المرور"},
    "first_name": {"fr": "Prénom", "en": "First name", "ar": "الاسم"},
    "last_name": {"fr": "Nom", "en": "Last name", "ar": "اللقب"},
    "governorate": {"fr": "Gouvernorat", "en": "Governorate", "ar": "الولاية"},
    "municipality": {"fr": "Commune", "en": "Municipality", "ar": "البلدية"},
    "preferred_language": {"fr": "Langue / dialecte préféré", "en": "Preferred language / dialect",
                           "ar": "اللغة / اللهجة المفضلة"},
    "coop_member_q": {"fr": "Je suis membre d'une coopérative ou association locale (facultatif)",
                      "en": "I am a member of a local cooperative or association (optional)",
                      "ar": "أنا عضو في تعاونية أو جمعية محلية (اختياري)"},
    "accept_terms": {"fr": "J'accepte les conditions d'utilisation et la politique de confidentialité",
                     "en": "I accept the terms of use and the privacy policy",
                     "ar": "أوافق على شروط الاستخدام وسياسة الخصوصية"},
    "remember_me": {"fr": "Rester connecté sur cet onglet", "en": "Keep me signed in on this tab",
                    "ar": "إبقائي متصلًا في هذه النافذة"},
    "send_reset": {"fr": "Envoyer le lien", "en": "Send reset link", "ar": "إرسال الرابط"},
    "new_password": {"fr": "Nouveau mot de passe", "en": "New password", "ar": "كلمة مرور جديدة"},
    "set_password": {"fr": "Changer le mot de passe", "en": "Change password", "ar": "تغيير كلمة المرور"},
    "err_empty_user": {"fr": "Saisissez votre nom d'utilisateur ou e-mail.", "en": "Enter your username or email.",
                       "ar": "أدخل اسم المستخدم أو البريد الإلكتروني."},
    "err_empty_pw": {"fr": "Saisissez votre mot de passe.", "en": "Enter your password.", "ar": "أدخل كلمة المرور."},
    "err_pw_match": {"fr": "Les deux mots de passe ne correspondent pas.", "en": "The two passwords do not match.",
                     "ar": "كلمتا المرور غير متطابقتين."},
    "err_terms": {"fr": "Vous devez accepter les conditions pour créer un compte.",
                  "en": "You must accept the terms to create an account.", "ar": "يجب قبول الشروط لإنشاء حساب."},
    "err_bad_login": {"fr": "Identifiant ou mot de passe incorrect, ou compte inactif.",
                      "en": "Wrong username/email or password, or the account is inactive.",
                      "ar": "اسم المستخدم أو كلمة المرور غير صحيحة، أو الحساب غير نشط.",
                      "tn": "الإسم ولا كلمة السر غالطين، ولا الحساب موش مفعّل."},
    "err_rate_limited": {"fr": "Trop de tentatives. Patientez une minute puis réessayez.",
                         "en": "Too many attempts. Wait a minute and try again.",
                         "ar": "محاولات كثيرة. انتظر دقيقة ثم أعد المحاولة."},
    "err_session": {"fr": "Votre session a expiré. Veuillez vous reconnecter.",
                    "en": "Your session has expired. Please log in again.",
                    "ar": "انتهت صلاحية الجلسة. يرجى تسجيل الدخول من جديد."},
    "err_backend": {"fr": "Le service est momentanément indisponible. Réessayez dans un instant.",
                    "en": "The backend service is temporarily unavailable. Please try again.",
                    "ar": "الخدمة غير متاحة مؤقتًا. حاول مرة أخرى."},
    "public_signup_note": {"fr": "Les comptes créés ici sont des comptes citoyens (COOP_MEMBER). Les comptes "
                                 "d'auditeur et d'administrateur sont créés par un administrateur national.",
                           "en": "Accounts created here are citizen accounts (COOP_MEMBER). Auditor and admin "
                                 "accounts are created by a national administrator.",
                           "ar": "الحسابات المنشأة هنا حسابات مواطنين. حسابات المدققين والمشرفين ينشئها مشرف وطني."},
    # ---- roles
    "role_NATIONAL_ADMIN": {"fr": "Administrateur national", "en": "National admin", "ar": "مشرف وطني"},
    "role_REGIONAL_AUDITOR": {"fr": "Auditeur régional", "en": "Regional auditor", "ar": "مدقق جهوي"},
    "role_COOP_MEMBER": {"fr": "Citoyen", "en": "Citizen", "ar": "مواطن", "tn": "مواطن"},
    "role_AGENT_SERVICE": {"fr": "Compte de service", "en": "Service account", "ar": "حساب خدمة"},
    # ---- sidebar / header
    "sign_out": {"fr": "Se déconnecter", "en": "Sign out", "ar": "تسجيل الخروج", "tn": "اخرج"},
    "refresh": {"fr": "Actualiser", "en": "Refresh", "ar": "تحديث"},
    "notifications": {"fr": "Notifications", "en": "Notifications", "ar": "الإشعارات", "tn": "التنبيهات"},
    "profile": {"fr": "Profil", "en": "Profile", "ar": "الملف الشخصي", "tn": "حسابي"},
    "unread": {"fr": "non lues", "en": "unread", "ar": "غير مقروءة"},
    "all_municipalities": {"fr": "Toutes les communes", "en": "All municipalities", "ar": "كل البلديات"},
    "scope": {"fr": "Périmètre", "en": "Scope", "ar": "النطاق"},
    "live_updates": {"fr": "Mettre à jour en direct", "en": "Update pages on new events", "ar": "تحديث مباشر"},
    "today": {"fr": "Aujourd'hui", "en": "Today", "ar": "اليوم"},
    "last_update": {"fr": "Dernière mise à jour", "en": "Last update", "ar": "آخر تحديث"},
    # ---- navigation groups and pages
    "nav_home": {"fr": "Accueil", "en": "Home", "ar": "الرئيسية", "tn": "الرئيسية"},
    "nav_participation": {"fr": "Participation", "en": "Participation", "ar": "المشاركة", "tn": "شارك"},
    "nav_monitoring": {"fr": "Surveillance", "en": "Monitoring", "ar": "المراقبة"},
    "nav_decisions": {"fr": "Décisions", "en": "Decisions", "ar": "القرارات"},
    "nav_trust": {"fr": "Confiance", "en": "Trust", "ar": "الثقة"},
    "nav_admin": {"fr": "Administration", "en": "Administration", "ar": "الإدارة"},
    "nav_account": {"fr": "Compte", "en": "Account", "ar": "الحساب", "tn": "حسابي"},
    "p_national": {"fr": "Tableau national", "en": "National dashboard", "ar": "اللوحة الوطنية"},
    "p_regional": {"fr": "Centre régional", "en": "Regional center", "ar": "المركز الجهوي"},
    "p_portal": {"fr": "Mon portail", "en": "My portal", "ar": "بوابتي", "tn": "البوابة متاعي"},
    "p_discover": {"fr": "Projets municipaux", "en": "Municipal projects", "ar": "مشاريع البلدية", "tn": "مشاريع البلدية"},
    "p_proposals_mine": {"fr": "Mes propositions", "en": "My proposals", "ar": "مقترحاتي", "tn": "اقتراحاتي"},
    "p_funding": {"fr": "Participer au financement", "en": "Participate in funding", "ar": "المساهمة في التمويل",
                  "tn": "ساهم في التمويل"},
    "p_history": {"fr": "Mon historique", "en": "My history", "ar": "سجلّي", "tn": "التاريخ متاعي"},
    "p_sites": {"fr": "Chantiers", "en": "Construction sites", "ar": "الحضائر"},
    "p_telemetry": {"fr": "Télémétrie & anomalies", "en": "Telemetry & anomalies", "ar": "القياسات والشذوذ"},
    "p_geo": {"fr": "Géo-surveillance", "en": "Geo monitoring", "ar": "المراقبة الجغرافية"},
    "p_proposals": {"fr": "Propositions citoyennes", "en": "Citizen proposals", "ar": "مقترحات المواطنين"},
    "p_qf": {"fr": "Financement quadratique", "en": "Quadratic funding", "ar": "التمويل التربيعي"},
    "p_budget": {"fr": "Budget & QF", "en": "Budget & QF", "ar": "الميزانية"},
    "p_ai": {"fr": "Centre IA", "en": "AI center", "ar": "مركز الذكاء الاصطناعي", "tn": "المساعد"},
    "p_assistant": {"fr": "Assistant IA", "en": "AI assistant", "ar": "المساعد الذكي", "tn": "المساعد"},
    "p_approvals": {"fr": "Approbations", "en": "Approvals", "ar": "الموافقات"},
    "p_chain": {"fr": "Transparence blockchain", "en": "Blockchain transparency", "ar": "شفافية سلسلة الكتل",
                "tn": "شفافية البلوكتشين"},
    "p_reports": {"fr": "Rapports", "en": "Reports", "ar": "التقارير"},
    "p_users": {"fr": "Utilisateurs", "en": "Users", "ar": "المستخدمون"},
    "p_service": {"fr": "Supervision du service", "en": "Service monitor", "ar": "مراقبة الخدمة"},
    "p_works": {"fr": "Travaux publics", "en": "Public works", "ar": "الأشغال العمومية"},
    # ---- page headers
    "h_national": {"fr": "Tableau de bord national de gouvernance", "en": "National Governance Dashboard",
                   "ar": "لوحة الحوكمة الوطنية"},
    "s_national": {"fr": "Vue nationale des budgets municipaux, des travaux publics, de la participation citoyenne "
                         "et de la surveillance assistée par l'IA.",
                   "en": "National overview of municipal budgets, public works, citizen participation, and "
                         "AI-assisted monitoring.",
                   "ar": "نظرة وطنية على ميزانيات البلديات والأشغال العمومية ومشاركة المواطنين والمراقبة بالذكاء الاصطناعي."},
    "h_regional": {"fr": "Centre de surveillance régional", "en": "Regional Monitoring Center", "ar": "مركز المراقبة الجهوي"},
    "s_regional": {"fr": "Les communes, chantiers, anomalies et décisions de votre périmètre.",
                   "en": "Municipalities, worksites, anomalies and decisions within your scope.",
                   "ar": "البلديات والحضائر والشذوذ والقرارات ضمن نطاقك."},
    "h_portal": {"fr": "Portail de participation citoyenne", "en": "Citizen Participation Portal",
                 "ar": "بوابة مشاركة المواطنين", "tn": "بوابة مشاركة المواطنين"},
    "welcome": {"fr": "Bienvenue", "en": "Welcome", "ar": "مرحبًا", "tn": "مرحبا بيك"},
    "h_ai": {"fr": "Centre d'intelligence municipale IA", "en": "AI Municipal Intelligence Center",
             "ar": "مركز الذكاء البلدي", "tn": "المساعد البلدي"},
    "h_chain": {"fr": "Transparence & vérification blockchain", "en": "Blockchain Transparency & Verification",
                "ar": "الشفافية والتحقق عبر سلسلة الكتل"},
    "h_funding": {"fr": "Participer au financement municipal", "en": "Participate in Municipal Funding",
                  "ar": "المساهمة في التمويل البلدي", "tn": "ساهم في تمويل بلديتك"},
    # ---- common
    "no_data": {"fr": "Aucune donnée pour le moment.", "en": "No data yet.", "ar": "لا توجد بيانات بعد."},
    "no_projects": {"fr": "Aucun projet n'est disponible dans cette commune pour le moment.",
                    "en": "No projects are currently available in this municipality.",
                    "ar": "لا توجد مشاريع متاحة في هذه البلدية حاليًا."},
    "search": {"fr": "Rechercher", "en": "Search", "ar": "بحث", "tn": "لوّج"},
    "category": {"fr": "Catégorie", "en": "Category", "ar": "الصنف"},
    "status": {"fr": "Statut", "en": "Status", "ar": "الحالة"},
    "all": {"fr": "Tous", "en": "All", "ar": "الكل"},
    "save": {"fr": "Enregistrer", "en": "Save", "ar": "حفظ"},
    "cancel": {"fr": "Annuler", "en": "Cancel", "ar": "إلغاء"},
    "confirm": {"fr": "Confirmer", "en": "Confirm", "ar": "تأكيد"},
    "details": {"fr": "Détails", "en": "Details", "ar": "التفاصيل"},
    "back": {"fr": "← Retour", "en": "← Back", "ar": "رجوع →"},
    "mark_all_read": {"fr": "Tout marquer comme lu", "en": "Mark all as read", "ar": "تعليم الكل كمقروء"},
    "mark_read": {"fr": "Marquer comme lu", "en": "Mark as read", "ar": "تعليم كمقروء"},
    "budget": {"fr": "Budget", "en": "Budget", "ar": "الميزانية"},
    "committed": {"fr": "Engagé", "en": "Committed", "ar": "ملتزم به"},
    "disbursed": {"fr": "Décaissé", "en": "Disbursed", "ar": "مصروف"},
    "active_works": {"fr": "Chantiers actifs", "en": "Active works", "ar": "أشغال جارية"},
    "completed": {"fr": "Terminés", "en": "Completed", "ar": "منتهية"},
    "critical_anomalies": {"fr": "Anomalies critiques", "en": "Critical anomalies", "ar": "شذوذ حرج"},
    "pending_approvals": {"fr": "Approbations en attente", "en": "Pending approvals", "ar": "موافقات معلّقة"},
    "pending_inspections": {"fr": "Inspections en attente", "en": "Pending inspections", "ar": "تفقدات معلّقة"},
    "citizens": {"fr": "Citoyens inscrits", "en": "Registered citizens", "ar": "مواطنون مسجلون"},
    "municipalities": {"fr": "Communes", "en": "Municipalities", "ar": "البلديات"},
    "governorates": {"fr": "Gouvernorats", "en": "Governorates", "ar": "الولايات"},
    "alerts": {"fr": "Alertes", "en": "Alerts", "ar": "التنبيهات"},
    "map": {"fr": "Carte", "en": "Map", "ar": "الخريطة"},
    "export": {"fr": "Exporter", "en": "Export", "ar": "تصدير"},
    # ---- role choice on the sign-in page
    "who_are_you": {"fr": "Vous êtes :", "en": "You are:", "ar": "أنت:", "tn": "إنتي:"},
    "role_hint_COOP_MEMBER": {"fr": "Participer aux projets de votre commune.",
                              "en": "Take part in your municipality's projects.",
                              "ar": "اقترح وادعم مشاريع لبلديتك.", "tn": "اقترح وعاون مشاريع لبلديتك."},
    "role_hint_REGIONAL_AUDITOR": {"fr": "Vérifier les travaux et les paiements.",
                                   "en": "Check public works and payments.",
                                   "ar": "راقب الحضائر والتفقدات والدفوعات في بلديتك."},
    "role_hint_NATIONAL_ADMIN": {"fr": "Superviser les municipalités.",
                                 "en": "Oversee the municipalities.",
                                 "ar": "أشرف على كل البلديات وأدر الحسابات."},
    "role_hint_AGENT_SERVICE": {"fr": "Accès technique réservé.",
                                "en": "Restricted technical access.",
                                "ar": "حساب تقني للقراءة فقط (مراقبة الخدمات)."},
    "role_mismatch": {"fr": "Ce compte est un compte « {actual} », pas « {chosen} ». Choisissez le bon rôle en haut.",
                      "en": "This account is a “{actual}” account, not “{chosen}”. Pick the right role above.",
                      "ar": "هذا الحساب من نوع «{actual}» وليس «{chosen}». اختر الدور الصحيح في الأعلى."},
    "staff_no_signup": {"fr": "Les comptes « {role} » ne se créent pas ici : un administrateur national les crée "
                              "dans « Utilisateurs ». Choisissez « Citoyen » pour créer un compte.",
                        "en": "“{role}” accounts are not created here: a national admin creates them under "
                              "“Users”. Choose “Citizen” to create an account.",
                        "ar": "حسابات «{role}» لا تُنشأ هنا: ينشئها مشرف وطني من صفحة «المستخدمون». اختر «مواطن» "
                              "لإنشاء حساب."},
    "all_governorates": {"fr": "Tous les gouvernorats", "en": "All governorates", "ar": "كل الولايات"},
    "public_projects": {"fr": "Projets publics", "en": "Public projects", "ar": "المشاريع العمومية"},
    "public_projects_sub": {"fr": "ouverts à tous, sans compte · ni coordonnées exactes ni données personnelles",
                            "en": "open to everyone, no account needed · no exact coordinates or personal data",
                            "ar": "متاحة للجميع دون حساب · دون إحداثيات دقيقة أو بيانات شخصية"},
    "search": {"fr": "Rechercher", "en": "Search", "ar": "بحث"},
    "pp_projects": {"fr": "Projets", "en": "Projects", "ar": "المشاريع"},
    "pp_in_munis": {"fr": "dans {n} commune(s)", "en": "in {n} municipalities", "ar": "في {n} بلدية"},
    "pp_contracted": {"fr": "Montant des contrats", "en": "Contracted", "ar": "قيمة العقود"},
    "pp_contracted_d": {"fr": "valeur totale des contrats", "en": "total contract value", "ar": "القيمة الجملية للعقود"},
    "pp_paid": {"fr": "Payé sur la blockchain", "en": "Paid on-chain", "ar": "مدفوع على البلوكشين"},
    "pp_paid_d": {"fr": "paiements confirmés sur la chaîne uniquement", "en": "only chain-confirmed payments",
                  "ar": "الدفوعات المؤكدة على السلسلة فقط"},
    "pp_progress": {"fr": "Avancement moyen", "en": "Average progress", "ar": "متوسط التقدم"},
    "pp_progress_d": {"fr": "étapes réalisées", "en": "milestone completion", "ar": "المراحل المنجزة"},
    "pp_card": {"fr": "{done}/{total} étapes vérifiées · avancement {progress} % · payé {paid} sur {value} ({share} %)",
                "en": "{done}/{total} milestones verified · progress {progress}% · paid {paid} of {value} ({share}%)",
                "ar": "{done}/{total} مراحل مُتحقق منها · التقدم {progress}% · مدفوع {paid} من {value} ({share}%)"},
    "no_project_here": {"fr": "Aucun projet public dans cette sélection pour le moment.",
                        "en": "No public project in this selection yet.",
                        "ar": "لا توجد مشاريع عمومية في هذا الاختيار حاليًا."},
    # ---- registration requests (four account types)
    "track_request": {"fr": "Suivre ma demande", "en": "Track my request", "ar": "متابعة طلبي", "tn": "تابع طلبي"},
    "backend_checking": {"fr": "Vérification de la connexion…", "en": "Checking the connection…",
                         "ar": "جارٍ التحقق من الاتصال…"},
    "backend_down_forms": {"fr": "Le serveur est momentanément indisponible : la connexion et les demandes de compte "
                                 "sont désactivées. Réessayez dans un instant.",
                           "en": "The server is unavailable right now: sign-in and account requests are disabled. "
                                 "Try again in a moment.",
                           "ar": "الخادم غير متاح حاليًا: تسجيل الدخول وطلبات الحسابات معطّلة. أعد المحاولة بعد قليل."},
    "retry": {"fr": "Réessayer", "en": "Retry", "ar": "إعادة المحاولة"},
    "citizen_immediate": {"fr": "Le compte citoyen est actif tout de suite après l'inscription.",
                          "en": "A citizen account is active right after sign-up.",
                          "ar": "حساب المواطن يصبح نشطًا مباشرة بعد التسجيل."},
    "staff_request_note": {"fr": "Cette demande doit être validée par un administrateur national avant l'activation "
                                 "du compte. Vous ne pourrez pas vous connecter avant la validation.",
                           "en": "This request must be approved by a national administrator before the account is "
                                 "activated. You cannot sign in until then.",
                           "ar": "يجب أن يوافق مشرف وطني على هذا الطلب قبل تفعيل الحساب. لا يمكنك الدخول قبل ذلك."},
    "service_request_note": {"fr": "Un compte de service est un accès technique réservé. Les identifiants sont générés "
                                   "par le serveur à l'approbation et remis une seule fois à l'administrateur.",
                             "en": "A service account is restricted technical access. Credentials are generated by "
                                   "the server on approval and handed once to the administrator.",
                             "ar": "حساب الخدمة وصول تقني مخصص. يولّد الخادم بيانات الدخول عند الموافقة وتُسلَّم مرة واحدة للمشرف."},
    "admin_request_warn": {"fr": "Le rôle d'administrateur national donne accès à toutes les communes. La demande "
                                 "sera examinée avec une attention particulière.",
                           "en": "The national administrator role gives access to every municipality. The request "
                                 "gets extra scrutiny.",
                           "ar": "دور المشرف الوطني يتيح الوصول إلى كل البلديات. سيُدرس الطلب بعناية خاصة."},
    "login_account_pending": {"fr": "Votre demande de compte est en attente de validation par un administrateur "
                                    "national : l'accès n'est pas encore actif. Consultez « Suivre ma demande ».",
                              "en": "Your account request is waiting for a national administrator's approval: access "
                                    "is not active yet. See “Track my request”.",
                              "ar": "طلبك في انتظار موافقة مشرف وطني: الوصول غير مفعّل بعد. راجع «متابعة طلبي»."},
    "login_account_not_approved": {"fr": "Votre demande de compte n'a pas été approuvée (refusée, expirée ou annulée). "
                                         "Consultez « Suivre ma demande » pour le motif.",
                                   "en": "Your account request was not approved (rejected, expired or cancelled). "
                                         "See “Track my request” for the reason.",
                                   "ar": "لم تتم الموافقة على طلبك (مرفوض أو منتهي أو ملغى). راجع «متابعة طلبي» لمعرفة السبب."},
    "login_service_account_unavailable": {"fr": "Ce compte de service est révoqué ou expiré : aucune connexion possible.",
                                          "en": "This service account is revoked or expired: it cannot sign in.",
                                          "ar": "حساب الخدمة هذا ملغى أو منتهي الصلاحية: لا يمكن الدخول به."},
    "role": {"fr": "Rôle", "en": "Role", "ar": "الدور"},
    "phone": {"fr": "Téléphone", "en": "Phone", "ar": "الهاتف"},
    "organization": {"fr": "Organisation", "en": "Organisation", "ar": "المؤسسة"},
    "position": {"fr": "Fonction", "en": "Position", "ar": "الوظيفة"},
    "reason_for_request": {"fr": "Motif de la demande", "en": "Reason for the request", "ar": "سبب الطلب"},
    "reason_help": {"fr": "20 caractères minimum : expliquez votre mission et pourquoi vous avez besoin de ce compte.",
                    "en": "At least 20 characters: explain your mission and why you need this account.",
                    "ar": "20 حرفًا على الأقل: اشرح مهمتك وسبب حاجتك لهذا الحساب."},
    "supporting_doc": {"fr": "Justificatif (facultatif : PDF, JPG, PNG)", "en": "Supporting document (optional: PDF, JPG, PNG)",
                       "ar": "وثيقة داعمة (اختيارية: PDF أو JPG أو PNG)"},
    "requested_municipality": {"fr": "Commune demandée", "en": "Requested municipality", "ar": "البلدية المطلوبة"},
    "service_name": {"fr": "Nom du service", "en": "Service name", "ar": "اسم الخدمة"},
    "service_description": {"fr": "Description technique", "en": "Technical description", "ar": "الوصف التقني"},
    "technical_owner": {"fr": "Responsable technique", "en": "Technical owner", "ar": "المسؤول التقني"},
    "responsible_admin": {"fr": "Administrateur responsable", "en": "Responsible administrator", "ar": "المشرف المسؤول"},
    "contact_email": {"fr": "E-mail de contact", "en": "Contact email", "ar": "بريد التواصل"},
    "requested_permissions": {"fr": "Permissions demandées", "en": "Requested permissions", "ar": "الصلاحيات المطلوبة"},
    "environment": {"fr": "Environnement", "en": "Environment", "ar": "البيئة"},
    "expires_on": {"fr": "Date d'expiration", "en": "Expiry date", "ar": "تاريخ الانتهاء"},
    "perm_READ_MONITORING": {"fr": "Lecture de la supervision", "en": "Read monitoring", "ar": "قراءة المراقبة"},
    "perm_SUBMIT_INSPECTIONS": {"fr": "Envoi d'inspections", "en": "Submit inspections", "ar": "إرسال التفقدات"},
    "perm_RECORD_QF_ALLOCATIONS": {"fr": "Enregistrement des allocations QF", "en": "Record QF allocations",
                                   "ar": "تسجيل توزيعات التمويل التربيعي"},
    "env_LOCAL_DEMO": {"fr": "Démo locale", "en": "Local demo", "ar": "عرض محلي"},
    "env_STAGING": {"fr": "Pré-production", "en": "Staging", "ar": "ما قبل الإنتاج"},
    "env_PRODUCTION": {"fr": "Production", "en": "Production", "ar": "الإنتاج"},
    "terms_version": {"fr": "Conditions d'utilisation, version {v}", "en": "Terms of use, version {v}",
                      "ar": "شروط الاستخدام، النسخة {v}"},
    "terms_text": {"fr": "Vos données servent uniquement à gérer votre compte et votre participation. Votre "
                         "acceptation est enregistrée avec la date et la version des conditions.",
                   "en": "Your data is used only to run your account and your participation. Your acceptance is "
                         "recorded with the date and the terms version.",
                   "ar": "تُستخدم بياناتك فقط لإدارة حسابك ومشاركتك. يُسجَّل قبولك مع التاريخ ونسخة الشروط."},
    "send_request": {"fr": "Envoyer la demande", "en": "Send the request", "ar": "إرسال الطلب"},
    "request_sent": {"fr": "Votre demande a été envoyée. Elle doit être validée par un administrateur national avant "
                           "l'activation du compte.",
                     "en": "Your request was sent. A national administrator must approve it before the account is "
                           "activated.",
                     "ar": "تم إرسال طلبك. يجب أن يوافق عليه مشرف وطني قبل تفعيل الحساب."},
    "request_id_keep": {"fr": "Numéro de demande : {id} — conservez-le pour suivre votre demande.",
                        "en": "Request number: {id} — keep it to track your request.",
                        "ar": "رقم الطلب: {id} — احتفظ به لمتابعة طلبك."},
    "new_request": {"fr": "Faire une autre demande", "en": "Make another request", "ar": "تقديم طلب آخر"},
    "track_as_person": {"fr": "Avec mon identifiant et mon mot de passe", "en": "With my username and password",
                        "ar": "باسم المستخدم وكلمة المرور"},
    "track_as_service": {"fr": "Avec le numéro de demande et l'e-mail (compte de service)",
                         "en": "With the request number and email (service account)",
                         "ar": "برقم الطلب والبريد (حساب خدمة)"},
    "request_number": {"fr": "Numéro de demande", "en": "Request number", "ar": "رقم الطلب"},
    "check_status": {"fr": "Voir l'état", "en": "Check status", "ar": "عرض الحالة"},
    "not_found_request": {"fr": "Aucune demande ne correspond à ces informations.",
                          "en": "No request matches these details.", "ar": "لا يوجد طلب يطابق هذه المعلومات."},
    "submitted_on": {"fr": "Envoyée le", "en": "Submitted on", "ar": "أُرسل في"},
    "reviewed_on": {"fr": "Examinée le", "en": "Reviewed on", "ar": "رُوجع في"},
    "decision_reason": {"fr": "Motif de la décision", "en": "Reason for the decision", "ar": "سبب القرار"},
    "info_requested": {"fr": "Information demandée par l'administrateur", "en": "Information requested by the administrator",
                       "ar": "المعلومات التي طلبها المشرف"},
    "your_answer": {"fr": "Votre réponse", "en": "Your answer", "ar": "ردّك"},
    "send_answer": {"fr": "Envoyer la réponse", "en": "Send the answer", "ar": "إرسال الرد"},
    "cancel_request": {"fr": "Annuler ma demande", "en": "Cancel my request", "ar": "إلغاء طلبي"},
    "cancel_confirm": {"fr": "Je confirme l'annulation (irréversible)", "en": "I confirm the cancellation (cannot be undone)",
                       "ar": "أؤكد الإلغاء (لا يمكن التراجع)"},
    "back_to_login": {"fr": "Retour à la connexion", "en": "Back to sign-in", "ar": "العودة إلى تسجيل الدخول"},
    "req_PENDING_APPROVAL": {"fr": "En attente de validation", "en": "Pending approval", "ar": "في انتظار الموافقة"},
    "req_APPROVED": {"fr": "Approuvée", "en": "Approved", "ar": "مقبول"},
    "req_REJECTED": {"fr": "Refusée", "en": "Rejected", "ar": "مرفوض"},
    "req_ADDITIONAL_INFORMATION_REQUIRED": {"fr": "Informations complémentaires demandées",
                                            "en": "More information required", "ar": "مطلوب معلومات إضافية"},
    "req_EXPIRED": {"fr": "Expirée", "en": "Expired", "ar": "منتهي الصلاحية"},
    "req_CANCELLED": {"fr": "Annulée", "en": "Cancelled", "ar": "ملغى"},
    "p_account_requests": {"fr": "Demandes de création de comptes", "en": "Account requests", "ar": "طلبات إنشاء الحسابات"},
    "reset_sent_note": {"fr": "Si un compte actif utilise cette adresse, un lien de réinitialisation vient d'être envoyé.",
                        "en": "If an active account uses this address, a reset link has just been sent.",
                        "ar": "إذا كان هناك حساب نشط بهذا العنوان، فقد أُرسل رابط إعادة التعيين."},
    "data_unavailable": {"fr": "Données indisponibles", "en": "Data unavailable", "ar": "البيانات غير متوفرة"},
}


def lang():
    return st.session_state.get("lang", "fr")


def t(key, **kw):
    code = lang()
    entry = T.get(key)
    if entry is None:
        return key
    text = entry.get(code)
    while text is None and code in FALLBACK:
        code = FALLBACK[code]
        text = entry.get(code)
    text = text if text is not None else key
    return text.format(**kw) if kw else text


def is_rtl():
    return lang() in RTL


def default_for(user):
    """Staff interface defaults to French; citizens get their preferred dialect."""
    if user.get("role") != "COOP_MEMBER":
        return "fr"
    dialect = (user.get("preferred_dialect") or "").lower()
    if dialect.startswith("fr"):
        return "fr"
    if dialect.startswith("en"):
        return "en"
    if dialect in ("ar", "ar-sa", "ar-msa"):
        return "ar"
    return "tn" if dialect.startswith("ar") else "fr"


def selector(key="lang_select", label_visibility="visible"):
    codes = list(LANGS)
    current = lang()
    choice = st.selectbox(t("language"), codes, index=codes.index(current) if current in codes else 0,
                          format_func=LANGS.get, key=key, label_visibility=label_visibility)
    if choice != current:
        st.session_state["lang"] = choice
        st.session_state["lang_chosen"] = True  # keep the user's choice over role defaults
        st.rerun()
