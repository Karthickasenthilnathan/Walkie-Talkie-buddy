from app.services.github_app import GitHubAppService
from app.services.secret_scanner import SecretScanner


class RepositoryIngestionService:

    def __init__(self):
        self.github = GitHubAppService()
        self.secret_scanner = SecretScanner()