from __future__ import annotations

import json
from pathlib import Path

from oba.oae.codebase.csharp_services import CSharpServiceExtractor


def test_csharp_service_extractor_finds_databases_routes_grpc_and_enums(tmp_path: Path) -> None:
    root = tmp_path / "service"
    root.mkdir()

    (root / "appsettings.json").write_text(
        json.dumps(
            {
                "ConnectionStrings": {
                    "MSSQL": "Data Source=10.101.14.20;initial catalog=Neptune_Subscription;user ID=sa;password=x",
                    "Scrat": "Server=10.101.14.20;Database=Filmnet-Scrat;user id=sa;password=x",
                }
            }
        ),
        encoding="utf-8",
    )

    (root / "SubscriptionController.cs").write_text(
        """
using Neptune.Grpc.Subscriptions;
using Microsoft.AspNetCore.Mvc;

[ApiController]
[Route("subscriptions")]
public class SubscriptionController : ControllerBase
{
    [HttpPost("redeem-voucher")]
    public void RedeemVoucher() {}
}

public enum SubscriptionStatus
{
    None = 0,
    Pending = 1,
    Active = 2
}

public class RedeemVoucherCodeCommandHandler
{
}
""",
        encoding="utf-8",
    )

    facts = CSharpServiceExtractor(tmp_path / "_workspace").extract(service_name="subscriptions", root=root)

    assert "Neptune_Subscription" in facts.databases
    assert "Filmnet-Scrat" in facts.databases
    assert "subscriptions" in facts.routes
    assert "POST /subscriptions/redeem-voucher" in facts.http_routes
    assert "Neptune.Grpc.Subscriptions" in facts.grpc_dependencies
    assert any(item.name == "SubscriptionStatus" for item in facts.enums)
    assert "RedeemVoucherCodeCommandHandler" in facts.handlers


def test_csharp_service_extractor_publishes_candidates(tmp_path: Path) -> None:
    root = tmp_path / "service"
    root.mkdir()
    (root / "appsettings.json").write_text(
        json.dumps({"ConnectionStrings": {"MSSQL": "Data Source=x;initial catalog=Watchstat;user ID=sa"}}),
        encoding="utf-8",
    )
    (root / "WatchProfileController.cs").write_text(
        """
using Microsoft.AspNetCore.Mvc;
[ApiController]
[Route("watch-profile")]
public class WatchProfileController : ControllerBase {}
""",
        encoding="utf-8",
    )

    workspace_root = tmp_path / "_workspace"
    workspace_root.mkdir()
    (workspace_root / "_pending").mkdir()
    (workspace_root / "_rejected").mkdir()
    (workspace_root / "_deferred").mkdir()

    result = CSharpServiceExtractor(workspace_root).publish(
        service_name="watchstat",
        root=root,
        batch_id="csharp-service",
    )

    assert result.files
    assert all(path.exists() for path in result.files)
