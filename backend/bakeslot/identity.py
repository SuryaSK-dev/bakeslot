"""Opt-in Cognito sign-in. Only the configured pool's admin-managed role is trusted."""
import os
from uuid import UUID
import boto3
from botocore.exceptions import BotoCoreError, ClientError


def identity(headers):
    pool = os.environ["IDENTITY_POOL"]
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    cognito = boto3.client("cognito-idp")
    try:
        user = cognito.get_user(AccessToken=token)
        member = cognito.admin_get_user(UserPoolId=pool, Username=user["Username"])
        attributes = {a["Name"]:a["Value"] for a in member["UserAttributes"]}
        subject = next(a["Value"] for a in user["UserAttributes"] if a["Name"]=="sub")
        if member["Enabled"] and attributes["sub"] == subject:
            return str(UUID(subject)), attributes.get("custom:staff") == "yes"
    except (ClientError,BotoCoreError,KeyError,ValueError,StopIteration):
        return None
    return None

