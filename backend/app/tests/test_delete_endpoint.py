import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core.database import SessionLocal
from app.models.repository import Repository
from app.models.user import User
from app.core.security import get_password_hash
from app.api.v1.auth import create_access_token

client = TestClient(app)

def test_delete_route():
    db = SessionLocal()
    try:
        # Create test user
        user = db.query(User).filter(User.email == "test_delete@example.com").first()
        if not user:
            user = User(
                id="test-delete-user-uuid",
                email="test_delete@example.com",
                hashed_password=get_password_hash("password123"),
                full_name="Delete User",
                role="DEVELOPER",
                is_active=True
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        # Create test repo
        repo = db.query(Repository).filter(Repository.name == "test_delete_repo").first()
        if not repo:
            repo = Repository(
                id="test-delete-repo-uuid",
                owner_id=user.id,
                name="test_delete_repo",
                github_url="https://github.com/octocat/Spoon-Knife",
                status="COMPLETE"
            )
            db.add(repo)
            db.commit()
            db.refresh(repo)

        # Get access token
        token = create_access_token(subject=user.id)
        headers = {"Authorization": f"Bearer {token}"}

        # Send delete request
        response = client.delete(f"/api/v1/repositories/{repo.id}", headers=headers)
        assert response.status_code == 204, response.json()

        # Verify deletion
        repo_deleted = db.query(Repository).filter(Repository.id == repo.id).first()
        assert repo_deleted is None
        print("DELETE endpoint verified successfully!")
    finally:
        db.close()
