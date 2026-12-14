from unittest.mock import Mock
from uuid import uuid4

from botocore.exceptions import ClientError

import pytest
from taskcat._dataclasses import S3BucketObj
from taskcat._s3_stage import _sync_wrap
from taskcat.exceptions import TaskCatException


class NoSuchBucket(ClientError):
    pass


@pytest.fixture
def bucket():
    client = Mock()
    client.exceptions.NoSuchBucket = NoSuchBucket
    client.get_bucket_location.return_value = {"LocationConstraint": "us-west-2"}
    return S3BucketObj(
        name="taskcat-artifacts",
        region="us-west-2",
        account_id="111122223333",
        partition="aws",
        s3_client=client,
        sigv4=False,
        auto_generated=True,
        regional_buckets=True,
        object_acl="private",
        taskcat_id=uuid4(),
        org_id=None,
    )


def test_reuses_regional_bucket_with_expected_owner(bucket):
    bucket.create()
    bucket.s3_client.get_bucket_location.assert_called_once_with(
        Bucket=bucket.name, ExpectedBucketOwner=bucket.account_id
    )
    bucket.s3_client.create_bucket.assert_not_called()


def test_aborts_on_regional_bucket_access_denied(bucket):
    bucket.s3_client.get_bucket_location.side_effect = ClientError(
        {
            "Error": {"Code": "AccessDenied"},
            "ResponseMetadata": {"HTTPStatusCode": 403},
        },
        "GetBucketLocation",
    )
    with pytest.raises(TaskCatException, match="Cannot verify that bucket"):
        bucket.create()
    bucket.s3_client.create_bucket.assert_not_called()
    bucket.s3_client.upload_file.assert_not_called()


def test_waits_for_new_regional_bucket_with_expected_owner(bucket):
    bucket.s3_client.get_bucket_location.side_effect = NoSuchBucket(
        {"Error": {"Code": "NoSuchBucket"}}, "GetBucketLocation"
    )
    bucket.create()
    bucket.s3_client.get_bucket_location.assert_called_once_with(
        Bucket=bucket.name, ExpectedBucketOwner=bucket.account_id
    )
    bucket.s3_client.create_bucket.assert_called_once_with(
        Bucket=bucket.name,
        CreateBucketConfiguration={"LocationConstraint": bucket.region},
    )
    bucket.s3_client.get_waiter.assert_called_once_with("bucket_exists")
    bucket.s3_client.get_waiter.return_value.wait.assert_called_once_with(
        Bucket=bucket.name, ExpectedBucketOwner=bucket.account_id
    )


@pytest.mark.parametrize(
    "regional_buckets, auto_generated", [(True, False), (False, True)]
)
def test_owner_check_is_scoped_to_generated_regional_buckets(
    bucket, regional_buckets, auto_generated
):
    bucket.regional_buckets = regional_buckets
    bucket.auto_generated = auto_generated
    bucket.s3_client.get_bucket_tagging.return_value = {
        "TagSet": [{"Key": "taskcat-id", "Value": bucket.taskcat_id.hex}]
    }
    bucket.create()
    bucket.s3_client.get_bucket_location.assert_called_once_with(Bucket=bucket.name)


def test_staging_uses_expected_owner_for_list_delete_and_upload(bucket, tmp_path):
    (tmp_path / "template.yaml").write_text("Resources: {}")
    bucket.s3_client.list_objects_v2.return_value = {
        "Contents": [{"Key": "project/old.yaml", "ETag": "old"}]
    }
    bucket.s3_client.delete_objects.return_value = {}

    _sync_wrap(bucket, "project", tmp_path, dry_run=False, exclude_prefix=[])

    bucket.s3_client.list_objects_v2.assert_called_once_with(
        Bucket=bucket.name, Prefix="project/", ExpectedBucketOwner=bucket.account_id
    )
    bucket.s3_client.delete_objects.assert_called_once_with(
        Bucket=bucket.name,
        Delete={"Objects": [{"Key": "project/old.yaml"}]},
        ExpectedBucketOwner=bucket.account_id,
    )
    bucket.s3_client.upload_file.assert_called_once()
    assert bucket.s3_client.upload_file.call_args.kwargs["ExtraArgs"] == {
        "ACL": bucket.object_acl,
        "ExpectedBucketOwner": bucket.account_id,
    }
