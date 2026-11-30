"""What happens when the app starts on a data folder."""
import os

from . import db, demo, discovery, ground_truth, perfil, seeds, v1


def startup(conn, tconn) -> dict:
    """Remove a demo that older versions loaded automatically, create the real seed projects,
    and associate already-imported conversations with them."""
    cleared = False
    if db.get_meta(conn, "demo_state") == "loaded" and db.get_meta(conn, "demo_manual") != "1":
        demo.clear(conn, tconn)
        cleared = True
    created = seeds.ensure(conn)
    if created:
        discovery.run(conn)
    # owner-provided knowledge, with provenance; once per version (never in a shared copy)
    gt = ground_truth.ensure(conn) if perfil.DUENO else None
    # Barrerapp V1: the owner's six active projects (once). PULSO_V1_BOOTSTRAP=0 only in the tests of the pre-V1
    # layers (seeds, ground truth, trajectories), which keep checking those layers on their own.
    six = v1.ensure(conn) if os.environ.get("PULSO_V1_BOOTSTRAP", "1") != "0" else []
    return {"legacy_demo_cleared": cleared, "seeds_created": len(created), "ground_truth": gt, "v1_projects": six}
