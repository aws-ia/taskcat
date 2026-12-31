import unittest
from pathlib import Path

import yaml
from botocore.exceptions import WaiterError

from taskcat.testing import CFNTest


class TestRetain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cur_dir = Path(__file__).parent
        templates = Path("../../../tests/data/")
        cls.template_dir = cur_dir / templates / "retain-resources"

    def test_from_file(self):
        test = CFNTest.from_file(project_root=self.template_dir.resolve())

        with test as stacks:

            for stack in stacks:

                bucket_name = ""

                for output in stack.outputs:

                    if output.key == "LogsBucketName":
                        bucket_name = output.value
                        break

                assert "logs" in bucket_name

                assert stack.region.name in bucket_name

        staging_buckets = {stack.region.s3_bucket.name for stack in stacks}
        self.assertTrue(staging_buckets, "Expected a staging bucket for this run")
        waiter = stacks[0].region.s3_bucket.s3_client.get_waiter("bucket_not_exists")
        for name in staging_buckets:
            try:
                waiter.wait(Bucket=name)
            except WaiterError as error:
                raise AssertionError(f"Staging bucket left behind: {name}") from error

    def test_from_dict(self):
        taskcat_config = self.template_dir / ".taskcat.yml"

        with open(taskcat_config.resolve()) as f:
            config = yaml.load(f.read(), Loader=yaml.SafeLoader)

        config["tests"]["log-bucket"]["parameters"]["KeepBucket"] = "TRUE"

        test = CFNTest.from_dict(config, project_root=self.template_dir.resolve())

        with test as stacks:
            pass

        for stack in stacks:
            session = stack.region.session

            s3 = session.resource("s3")

            for output in stack.outputs:

                if output.key == "LogsBucketName":
                    bucket = s3.Bucket(output.value)
                    bucket.wait_until_exists()
                    bucket.delete()
                    bucket.wait_until_not_exists()
                    break
