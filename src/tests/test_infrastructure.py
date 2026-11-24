import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
AZ = shutil.which("az")


@unittest.skipUnless(AZ, "Azure CLI is required for infrastructure tests")
class TokenStoreInfrastructureTests(unittest.TestCase):
    def compile_template(self, name):
        template = ROOT / "infra" / name
        self.assertTrue(template.is_file(), f"Missing infrastructure template: {name}")
        result = subprocess.run(
            [AZ, "bicep", "build", "--file", str(template), "--stdout"],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    def test_easy_auth_uses_key_vault_sas_without_injecting_it_into_app(self):
        template = self.compile_template("main.bicep")
        app = next(resource for resource in template["resources"]
                   if resource["type"] == "Microsoft.App/containerApps")
        auth = next(resource for resource in template["resources"]
                    if resource["type"] == "Microsoft.App/containerApps/authConfigs")
        store = auth["properties"]["login"]["tokenStore"]
        self.assertTrue(store["enabled"])
        secret_name = store["azureBlobStorage"]["sasUrlSettingName"]
        secret = next(secret for secret in app["properties"]["configuration"]["secrets"]
                      if secret["name"] == secret_name)
        self.assertEqual(secret["keyVaultUrl"], "[parameters('tokenStoreSasSecretUri')]")
        self.assertEqual(secret["identity"], "[parameters('identityResourceId')]")
        self.assertNotIn("value", secret)
        for container in app["properties"]["template"]["containers"]:
            for variable in container["env"]:
                self.assertNotEqual(variable.get("secretRef"), secret_name)
                self.assertNotIn("SAS", variable["name"])
                self.assertNotIn("TOKEN", variable["name"])
        self.assertNotIn("sas", json.dumps(template.get("outputs", {})).lower())

    def test_blob_endpoint_is_public_but_container_is_private_and_https_only(self):
        template = self.compile_template("token-store.bicep")
        account = next(resource for resource in template["resources"]
                       if resource["type"] == "Microsoft.Storage/storageAccounts")
        properties = account["properties"]
        self.assertEqual(properties["publicNetworkAccess"], "Enabled")
        self.assertEqual(properties["networkAcls"]["defaultAction"], "Allow")
        self.assertFalse(properties["allowBlobPublicAccess"])
        self.assertTrue(properties["supportsHttpsTrafficOnly"])
        self.assertEqual(properties["minimumTlsVersion"], "TLS1_2")
        container = next(resource for resource in template["resources"]
                         if resource["type"].endswith("/blobServices/containers"))
        self.assertEqual(container["properties"]["publicAccess"], "None")
        self.assertNotIn("sas", json.dumps(template.get("outputs", {})).lower())


if __name__ == "__main__":
    unittest.main()
