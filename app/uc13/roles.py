"""Roles, permissions and request identity.

Identity comes from the Databricks Apps proxy header ``X-Forwarded-Email`` (``LOCAL_DEV_USER`` locally). The
deployer is the bootstrap admin: emails in ``BOOTSTRAP_ADMINS`` (set at deploy time from the CLI's current user)
or the app's creator. Admins assign roles in-app (Lakebase, audited, last-admin guard) and may "view as" any role
(header ``X-View-As-Role``), which then fully replaces their permissions so every persona can be walked.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ROLES = {
    "FINANCE_SUBMITTER": "Finance submitter",
    "MAPPING_OWNER": "Mapping owner",
    "DEMAND_PLANNER": "Demand planner",
    "REPORTING_ADMIN": "Reporting / Admin",
}
ADMIN = "REPORTING_ADMIN"

PERMISSIONS = {
    "submit": {"FINANCE_SUBMITTER", ADMIN},
    "revalidate": {"FINANCE_SUBMITTER", ADMIN},
    "waive_issue": {"FINANCE_SUBMITTER", ADMIN},
    "decide_mapping": {"MAPPING_OWNER", ADMIN},
    "create_mapping": {"MAPPING_OWNER", ADMIN},
    "certify_dataset": {"DEMAND_PLANNER", "FINANCE_SUBMITTER", "MAPPING_OWNER", ADMIN},
    "publish": {ADMIN},
    "manage_roles": {ADMIN},
    "reset_demo": {ADMIN},
    "run_rules": {ADMIN},
    "resend_notification": {ADMIN},
}
PERMISSION_LABELS = {
    "submit": "Upload / resubmit finance workbooks", "revalidate": "Re-run validation", "waive_issue": "Waive non-blocking issues",
    "decide_mapping": "Approve / override / reject mappings", "create_mapping": "Add or retire mappings",
    "certify_dataset": "Certify owned datasets for the period", "publish": "Trigger / retry publishing",
    "manage_roles": "Assign roles", "reset_demo": "Reset the demo", "run_rules": "Evaluate reminder rules",
    "resend_notification": "Resend notifications",
}


@dataclass
class Identity:
    email: str
    roles: set[str] = field(default_factory=set)       # real roles
    bootstrap: bool = False
    view_as: str | None = None

    @property
    def is_admin(self) -> bool:
        return bool(ADMIN in self.roles or self.bootstrap)

    @property
    def effective_roles(self) -> set[str]:
        if self.view_as and self.is_admin:
            return {self.view_as}
        return set(self.roles) | ({ADMIN} if self.bootstrap else set())

    @property
    def effective_role(self) -> str:
        eff = self.effective_roles
        for r in ROLES:
            if r in eff:
                return r
        return "VIEWER"

    def can(self, perm: str) -> bool:
        return bool(self.effective_roles & PERMISSIONS[perm])

    def as_dict(self) -> dict:
        return {"email": self.email, "roles": sorted(self.roles), "bootstrap_admin": self.bootstrap, "is_admin": self.is_admin,
                "view_as": self.view_as if self.is_admin else None, "effective_roles": sorted(self.effective_roles),
                "effective_role": self.effective_role, "effective_role_label": ROLES.get(self.effective_role, "Viewer (read-only)"),
                "permissions": {p: self.can(p) for p in PERMISSIONS}}


class Forbidden(PermissionError):
    pass


def require(ident: Identity, perm: str):
    if not ident.can(perm):
        raise Forbidden(f"Role '{ROLES.get(ident.effective_role, 'Viewer')}' may not: {PERMISSION_LABELS[perm]}")
