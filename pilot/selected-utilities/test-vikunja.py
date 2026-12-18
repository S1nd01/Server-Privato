import json
import os
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:13456/api/v1"
def call(path, method="GET", token=None, body=None, codes=(200,)):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=6) as result:
            data, code = result.read(), result.status
    except urllib.error.HTTPError as error:
        data, code = error.read(), error.code
    assert code in codes, (method, path, code)
    return json.loads(data) if data else None

call("/projects", codes=(401, 403))
call("/projects", "PUT", body={"title": "anonymous attempt"}, codes=(401, 403))
call("/register", "POST", body={"username": "should-not-exist", "email": "no@example.org",
     "password": os.environ["TEST_PASSWORD"]}, codes=(400, 403, 404, 405))
token = call("/login", "POST", body={"username": "fixture",
             "password": os.environ["TEST_PASSWORD"]})["token"]
project = call("/projects", "PUT", token, {"title": "Synthetic projects"}, (200, 201))["id"]
task = call(f"/projects/{project}/tasks", "PUT", token, {"title": "Synthetic task"},
            (200, 201))["id"]
assert call(f"/tasks/{task}", token=token)["title"] == "Synthetic task"
call(f"/tasks/{task}", "POST", token, {"title": "Updated task"})
assert call(f"/tasks/{task}", token=token)["title"] == "Updated task"
call(f"/tasks/{task}", "DELETE", token, codes=(200, 204))
call(f"/tasks/{task}", token=token, codes=(404,))
call(f"/projects/{project}", "DELETE", token, codes=(200, 204))
print("Vikunja: anonymous read/write and signup denied; login and task CRUD passed.")
