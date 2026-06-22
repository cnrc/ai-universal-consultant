from app.models.phase2 import CustomerAccount
from app.repositories.base import BaseRepository


class CustomerAccountRepository(BaseRepository[CustomerAccount]):
    def __init__(self, session) -> None:
        super().__init__(session, CustomerAccount)
