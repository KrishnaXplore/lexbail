import os
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

MONGODB_URL = os.getenv("MONGODB_URL")
client = MongoClient(MONGODB_URL) if MONGODB_URL else None
db = client["test"] if client is not None else None


def get_db():
    return db
