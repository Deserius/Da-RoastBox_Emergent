"""MongoDB connection and collections."""
import os
from motor.motor_asyncio import AsyncIOMotorClient

_client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = _client[os.environ["DB_NAME"]]

users_collection = db["users"]
sessions_collection = db["sessions"]
roasts_collection = db["roasts"]
credits_collection = db["credit_transactions"]
payments_collection = db["payment_transactions"]
