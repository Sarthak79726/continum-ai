"""
Explicit database schema, demo account, and sample dataset bootstrap utility.
Run manually or as a pre-deploy command:
    python -m app.bootstrap
"""
import logging
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import settings
from app.database.session import Base, engine, SessionLocal
from app.core.security import get_password_hash
from app.models.all_models import AuditLog, User, UserRole, Project

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("continuum.bootstrap")


def ensure_demo_admin_user(db) -> User:
    admin_user = db.query(User).filter(User.email == "demo@continuum.ai").first()
    if not admin_user:
        admin_user = User(
            name="Continuum Demo Admin",
            email="demo@continuum.ai",
            password_hash=get_password_hash("password123"),
            role=UserRole.ADMIN.value,
            is_active=True,
        )
        db.add(admin_user)
        db.commit()
        db.refresh(admin_user)
    return admin_user


def run_bootstrap(seed_sample_project: bool = True):
    logger.info("Initializing database metadata...")
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        admin_user = ensure_demo_admin_user(db)
        if seed_sample_project and db.query(Project).count() == 0:
            last_load = db.query(AuditLog).filter(AuditLog.action == "DEMO_DATASET_LOADED").order_by(AuditLog.id.desc()).first()
            last_purge = db.query(AuditLog).filter(AuditLog.action.in_(["DEMO_DATASET_PURGED", "DEMO_PROJECT_DELETED"])).order_by(AuditLog.id.desc()).first()
            if last_purge and (not last_load or last_purge.id > last_load.id):
                logger.info("Demo dataset was previously deleted/purged; skipping baseline seed.")
            else:
                from app.services.sample_data.generator import load_sample_dataset
                logger.info("Seeding baseline Smart Campus demonstration project...")
                load_sample_dataset(db, admin_user)
                logger.info("Baseline demonstration project seeded successfully.")
        else:
            logger.info("Database already contains project records; skipping demo seed.")
    finally:
        db.close()


if __name__ == "__main__":
    run_bootstrap(seed_sample_project=settings.AUTO_SEED_DEMO)
