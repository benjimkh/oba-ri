from __future__ import annotations

import json
from pathlib import Path

from oba.oae.codebase.workflow_linker import WorkflowLinker


def _build_service(root: Path) -> None:
    root.mkdir()
    (root / "appsettings.json").write_text(
        json.dumps(
            {
                "ConnectionStrings": {
                    "MSSQL": "Data Source=x;initial catalog=Neptune_Subscription;user ID=sa",
                    "Scrat": "Server=x;Database=Filmnet-Scrat;user id=sa",
                }
            }
        ),
        encoding="utf-8",
    )
    (root / "Worker.cs").write_text(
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

public class CreateSubscriptionWithInAppPurchaseCommandHandler {}
public class ActivateNewSubscriptionEventConsumer {}

public class Flow
{
    public void X()
    {
        var x = "CreateSubscriptionWithInAppPurchase";
        var y = "HasActiveSubscriptionAsync";
        var z = "GetLastActiveSubscriptionAsync";
    }
}
""",
        encoding="utf-8",
    )


def test_workflow_linker_creates_workflow_links(tmp_path: Path) -> None:
    root = tmp_path / "service"
    _build_service(root)

    workspace_root = tmp_path / "_workspace"
    workspace_root.mkdir()
    (workspace_root / "_pending").mkdir()
    (workspace_root / "_rejected").mkdir()
    (workspace_root / "_deferred").mkdir()

    linker = WorkflowLinker(workspace_root)
    links = linker.link(service_name="subscriptions", root=root)

    assert links
    assert any("in-app-subscription-purchase" in item.workflow_name for item in links)
    assert any("subscription-access-check" in item.workflow_name for item in links)
    purchase_link = next(item for item in links if "in-app-subscription-purchase" in item.workflow_name)
    assert purchase_link.handler_evidence
    assert purchase_link.http_evidence


def test_workflow_linker_publishes_candidates(tmp_path: Path) -> None:
    root = tmp_path / "service"
    _build_service(root)

    workspace_root = tmp_path / "_workspace"
    workspace_root.mkdir()
    (workspace_root / "_pending").mkdir()
    (workspace_root / "_rejected").mkdir()
    (workspace_root / "_deferred").mkdir()

    result = WorkflowLinker(workspace_root).publish(
        service_name="subscriptions",
        root=root,
        batch_id="workflow-linker",
    )

    assert result.files
    assert all(path.exists() for path in result.files)
    payload = result.files[0].read_text(encoding="utf-8")
    assert "handler_evidence" in payload
    assert "http_evidence" in payload
