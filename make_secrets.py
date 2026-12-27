"""Sign in to Earth Engine on this laptop and save the key for Forest Watch.

The key is written straight into .streamlit/secrets.toml and is never printed.
"""
import os

import ee

PROJECT = "forest-watch-project"

ee.Authenticate(auth_mode="localhost", force=True)
ee.Initialize(project=PROJECT)
ee.Number(1).getInfo()  # fails here if this account cannot use the project

args = ee.oauth.get_credentials_arguments()
folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".streamlit")
os.makedirs(folder, exist_ok=True)

with open(os.path.join(folder, "secrets.toml"), "w", encoding="utf-8") as f:
    f.write("[gee]\n")
    f.write('project_id = "%s"\n' % PROJECT)
    for name in ("client_id", "client_secret", "refresh_token"):
        f.write('%s = "%s"\n' % (name, args[name]))

print("SUCCESS: your key is saved. Now run the app.")
