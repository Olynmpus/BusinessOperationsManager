from contextlib import contextmanager

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

from src.database.models import (
    Base,
    Client,
    Permission,
    User,
    UserPermission,
)
from src.security.engagement_service import create_engagement
from src.ui import engagements as engagements_ui


def test_engagements_page_renders_with_isolated_database(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    IsolatedSession = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    permissions = [
        "engagements.view",
        "engagements.create",
        "engagements.edit",
        "engagements.delete",
    ]

    try:
        with IsolatedSession() as session:
            user = User(
                username="ui_test_user",
                display_name="UI Test User",
                password_hash="test-password-hash",
                is_active=True,
                must_change_password=False,
                failed_login_attempts=0,
            )
            session.add(user)
            session.flush()

            user_id = user.id

            for code in permissions:
                module, action = code.split(".", 1)
                permission = session.scalar(
                    select(Permission).where(
                        Permission.code == code
                    )
                )

                if permission is None:
                    permission = Permission(
                        code=code,
                        module=module,
                        action=action,
                        description=f"Test permission: {code}",
                    )
                    session.add(permission)
                    session.flush()

                session.add(
                    UserPermission(
                        user_id=user_id,
                        permission_id=permission.id,
                        allowed=True,
                        reason="Isolated UI smoke test",
                    )
                )

            client = Client(
                client_type="organisation",
                legal_name="Isolated Test Organisation",
                country_code="AU",
                created_by_user_id=user_id,
            )
            session.add(client)
            session.flush()

            engagement = create_engagement(
                session=session,
                actor_user_id=user_id,
                client_id=client.id,
                reference="UI-TEST-001",
                name="Engagement UI Smoke Test",
                budget_currency="AUD",
            )

            session.commit()

        @contextmanager
        def isolated_get_session():
            session = IsolatedSession()
            try:
                yield session
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        monkeypatch.setattr(
            engagements_ui,
            "get_session",
            isolated_get_session,
        )

        def render_page(user_id):
            from src.ui import engagements as engagements_ui
            engagements_ui.show_engagements(user_id)

        app = AppTest.from_function(
            render_page,
            args=(user_id,),
        ).run()

        assert len(app.exception) == 0, [
            item.value for item in app.exception
        ]

        assert any(
            item.value == "Engagements"
            for item in app.title
        )

        assert any(
            "Engagement UI Smoke Test" in str(item.value)
            for item in app.dataframe
        )

    finally:
        engine.dispose()

