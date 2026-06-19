"""Authorization gate.

CloudFall places real resources and runs adjacency/side-channel probes. Those
actions are legitimate ONLY between resources you own and control. This module
makes the operator assert that, in band, before any command that touches a real
cloud or emits a malformed/active network probe.

This is a speed bump and a statement of intent, not a security control. It does
not and cannot verify ownership. The legal and ethical responsibility is the
operator's. See ETHICS.md.
"""

from __future__ import annotations

import os
import sys

AUTH_ENV = "CLOUDFALL_AUTHORIZED"

NOTICE = """\
CloudFall — authorized-use-only research tooling
------------------------------------------------
You are about to run an action that touches a real cloud account or emits an
active network probe. By proceeding you assert ALL of the following:

  * Every target resource is owned and controlled by you (own-account only).
  * You will not target third-party tenants, accounts, or networks.
  * You will not exfiltrate real secrets; channels are validated with synthetic,
    operator-planted markers only.
  * You accept responsibility for cost, blast radius, and provider terms.

Re-run with --i-am-authorized, or set CLOUDFALL_AUTHORIZED=1, to confirm.
"""


class AuthorizationError(RuntimeError):
    pass


def is_authorized(flag: bool = False) -> bool:
    return bool(flag) or os.environ.get(AUTH_ENV, "") not in ("", "0", "false", "False")


def require_authorization(action: str, *, flag: bool = False) -> None:
    """Raise unless the operator has acknowledged authorization.

    Call this from any command that (a) calls a real cloud API or (b) sends
    active/malformed packets. Dry-run, fixtures, and pure codegen do NOT call
    this — they touch nothing. Note: CloudFall does not apply OpenTofu itself
    (you run ``tofu apply`` directly), so there is no apply-time gate here; the
    generated config is tagged own-account-only and applying it is the
    operator's responsibility (see ETHICS.md).
    """
    if is_authorized(flag):
        return
    sys.stderr.write(NOTICE)
    raise AuthorizationError(
        f"Refusing to '{action}': authorization not acknowledged "
        f"(pass --i-am-authorized or set {AUTH_ENV}=1)."
    )
