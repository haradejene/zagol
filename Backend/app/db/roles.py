"""Database role names (ARCHITECTURE section 9). Created by migration 0001 as NOLOGIN group roles.

Ops grants a LOGIN user membership in one of them. The API additionally runs `SET ROLE
zagol_app` on every pooled connection, so even owner credentials get least privilege.
"""

from __future__ import annotations

from typing import Final

APP_ROLE: Final = "zagol_app"
ANALYTICS_ROLE: Final = "zagol_analytics"
MAINTENANCE_ROLE: Final = "zagol_maintenance"
ALL_ROLES: Final = (APP_ROLE, ANALYTICS_ROLE, MAINTENANCE_ROLE)
