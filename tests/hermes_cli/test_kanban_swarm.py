import json

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_swarm import (
    SAAS_MVP_ROLE_ORDER,
    SwarmWorkerSpec,
    build_saas_mvp_workers,
    create_saas_mvp_swarm,
    create_swarm,
    latest_blackboard,
    post_blackboard_update,
)


def test_create_swarm_builds_parallel_workers_verifier_and_synthesizer(tmp_path):
    conn = kb.connect(tmp_path / "kanban.db")
    try:
        created = create_swarm(
            conn,
            goal="Map the target market and produce a decision memo.",
            workers=[
                SwarmWorkerSpec(profile="researcher-a", title="Market scan", body="Find competitors"),
                SwarmWorkerSpec(profile="researcher-b", title="Customer scan", body="Find customer pains"),
            ],
            verifier_assignee="reviewer",
            synthesizer_assignee="writer",
            tenant="intel",
            created_by="orchestrator",
        )

        root = kb.get_task(conn, created.root_id)
        workers = [kb.get_task(conn, tid) for tid in created.worker_ids]
        verifier = kb.get_task(conn, created.verifier_id)
        synthesizer = kb.get_task(conn, created.synthesizer_id)

        assert root.status == "done"
        assert root.assignee == "orchestrator"
        assert [task.status for task in workers] == ["ready", "ready"]
        assert [task.assignee for task in workers] == ["researcher-a", "researcher-b"]
        assert verifier.status == "todo"
        assert synthesizer.status == "todo"
        assert set(kb.parent_ids(conn, created.verifier_id)) == set(created.worker_ids)
        assert kb.parent_ids(conn, created.synthesizer_id) == [created.verifier_id]
        assert all(created.root_id in (task.body or "") for task in workers)
    finally:
        conn.close()


def test_swarm_blackboard_merges_structured_updates(tmp_path):
    conn = kb.connect(tmp_path / "kanban.db")
    try:
        created = create_swarm(
            conn,
            goal="Collect evidence.",
            workers=[SwarmWorkerSpec(profile="researcher", title="Evidence", body="Find proof")],
            verifier_assignee="reviewer",
            synthesizer_assignee="writer",
        )

        post_blackboard_update(
            conn,
            created.root_id,
            author="researcher",
            key="sources",
            value=["https://example.com/a"],
        )
        post_blackboard_update(
            conn,
            created.root_id,
            author="reviewer",
            key="risks",
            value={"missing_primary_source": True},
        )

        board = latest_blackboard(conn, created.root_id)
        assert board["sources"] == ["https://example.com/a"]
        assert board["risks"] == {"missing_primary_source": True}
        assert board["_authors"]["sources"] == "researcher"
    finally:
        conn.close()


def test_swarm_verifier_and_synthesis_are_dependency_gated(tmp_path):
    conn = kb.connect(tmp_path / "kanban.db")
    try:
        created = create_swarm(
            conn,
            goal="Research two branches then verify and synthesize.",
            workers=[
                SwarmWorkerSpec(profile="a", title="Branch A", body="A"),
                SwarmWorkerSpec(profile="b", title="Branch B", body="B"),
            ],
            verifier_assignee="reviewer",
            synthesizer_assignee="writer",
        )

        kb.complete_task(
            conn,
            created.worker_ids[0],
            summary="A done",
            metadata={"confidence": 0.8},
        )
        kb.recompute_ready(conn)
        assert kb.get_task(conn, created.verifier_id).status == "todo"
        assert kb.get_task(conn, created.synthesizer_id).status == "todo"

        kb.complete_task(conn, created.worker_ids[1], summary="B done")
        kb.recompute_ready(conn)
        assert kb.get_task(conn, created.verifier_id).status == "ready"
        assert kb.get_task(conn, created.synthesizer_id).status == "todo"

        kb.complete_task(
            conn,
            created.verifier_id,
            summary="Verified both branches",
            metadata={"gate": "pass"},
        )
        kb.recompute_ready(conn)
        assert kb.get_task(conn, created.synthesizer_id).status == "ready"
    finally:
        conn.close()


def test_build_saas_mvp_workers_creates_the_seven_specialist_roles():
    workers = build_saas_mvp_workers(
        "Build an AI Website Audit SaaS for local service businesses.",
        profile_map={"qa": "qa-specialist", "launch": "growth"},
    )

    assert [worker.profile for worker in workers] == [
        "research",
        "product",
        "ux",
        "frontend",
        "backend",
        "qa-specialist",
        "growth",
    ]
    assert [worker.title for worker in workers] == [
        "SaaS MVP Research Agent",
        "SaaS MVP Product Agent",
        "SaaS MVP UX Agent",
        "SaaS MVP Frontend Agent",
        "SaaS MVP Backend Agent",
        "SaaS MVP QA Agent",
        "SaaS MVP Launch Agent",
    ]
    assert "independently first" in workers[0].body
    assert "validate the market" in workers[0].body
    assert "QA attacks" in workers[5].body
    assert "landing page" in workers[6].body


def test_create_saas_mvp_swarm_records_preset_and_dependency_graph(tmp_path):
    conn = kb.connect(tmp_path / "kanban.db")
    try:
        created = create_saas_mvp_swarm(
            conn,
            goal="Build a SaaS that audits local business websites and drafts outreach.",
            verifier_assignee="qa-lead",
            synthesizer_assignee="founder-chief-of-staff",
            profile_map={"research": "market-intel"},
            tenant="mvp-lab",
            created_by="founder",
        )

        assert len(created.worker_ids) == 7
        root = kb.get_task(conn, created.root_id)
        verifier = kb.get_task(conn, created.verifier_id)
        synth = kb.get_task(conn, created.synthesizer_id)
        workers = [kb.get_task(conn, tid) for tid in created.worker_ids]

        assert root.status == "done"
        assert root.assignee == "founder"
        assert workers[0].assignee == "market-intel"
        assert workers[0].title == "SaaS MVP Research Agent"
        assert all(task.status == "ready" for task in workers)
        assert verifier.assignee == "qa-lead"
        assert verifier.title == "Verify SaaS MVP swarm outputs"
        assert synth.assignee == "founder-chief-of-staff"
        assert synth.title == "Synthesize SaaS MVP blueprint"
        assert set(kb.parent_ids(conn, created.verifier_id)) == set(created.worker_ids)
        assert kb.parent_ids(conn, created.synthesizer_id) == [created.verifier_id]

        board = latest_blackboard(conn, created.root_id)
        assert board["topology"]["preset"] == "saas-mvp-7-agent"
        assert board["topology"]["worker_roles"] == list(SAAS_MVP_ROLE_ORDER)
    finally:
        conn.close()


def test_create_saas_mvp_swarm_is_idempotent_without_duplicate_preset_blackboard(tmp_path):
    conn = kb.connect(tmp_path / "kanban.db")
    try:
        first = create_saas_mvp_swarm(
            conn,
            goal="Build a URL audit SaaS.",
            verifier_assignee="qa-lead",
            synthesizer_assignee="founder",
            idempotency_key="url-audit-saas",
        )
        second = create_saas_mvp_swarm(
            conn,
            goal="Build a URL audit SaaS.",
            verifier_assignee="qa-lead",
            synthesizer_assignee="founder",
            idempotency_key="url-audit-saas",
        )

        assert first.as_dict() == second.as_dict()
        comments = kb.list_comments(conn, first.root_id)
        topology_comments = [
            comment for comment in comments if comment.body.startswith("[swarm:blackboard]")
        ]
        assert len(topology_comments) == 2  # generic topology + preset topology
        assert latest_blackboard(conn, first.root_id)["topology"]["preset"] == "saas-mvp-7-agent"
    finally:
        conn.close()


def test_build_saas_mvp_workers_rejects_unknown_role_profile():
    try:
        build_saas_mvp_workers("Build a SaaS.", profile_map={"copywriter": "growth"})
    except ValueError as exc:
        assert "unknown SaaS MVP role" in str(exc)
    else:
        raise AssertionError("expected ValueError")
