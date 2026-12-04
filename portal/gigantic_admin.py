"""Portal adapter: same local profile/database/health gate as parcel issuance."""
import os
from typing import Any

from portal.parcel_admin import local_target, validate_local_target


class LocalGiganticAdmin:
    @classmethod
    def from_profile(cls) -> "LocalGiganticAdmin":
        manager, _ = local_target()
        validate_local_target(manager)
        from app.business.gameplay import GameplayService
        from app.business.gigantic_raids import GiganticRaids
        from app.business.local_compat.local_gigantic_schedule import LocalGiganticSchedule

        admin = cls(manager, LocalGiganticSchedule(GiganticRaids(GameplayService()),
                                                 instance=manager.settings["local_instance"]))
        admin.validate_target()
        return admin

    def __init__(self, manager: Any, controller: Any) -> None:
        self.manager, self.controller = manager, controller

    def validate_target(self) -> None:
        from app import config

        db = config.load_config().db
        if (os.environ.get("ONI_ENVIRONMENT") != "local-test"
                or (db.host, db.port, db.name) != ("127.0.0.1", 3307, "onisoul_local_test")):
            raise ValueError("巨恶热控仅限现有 local-test 数据库")
        self.controller.validate_target()
        validate_local_target(self.manager)

    def read(self) -> dict:
        self.validate_target()
        return self.controller.read()

    def execute(self, command: dict, operator: str) -> dict:
        self.validate_target()
        return self.controller.execute(command, operator=operator)
