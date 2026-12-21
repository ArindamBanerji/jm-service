import sys
path = "hosted/tests/conftest.py"
with open(path) as f:
    lines = f.readlines()

# Find line 121 (the response = jm_client.post line)
# Insert cleanup before it
new_lines = []
for i, line in enumerate(lines):
    if line.strip().startswith('response = jm_client.post(') and i > 115 and i < 130:
        new_lines.append('    import time as _time\n')
        new_lines.append('    for sp in jm_client.get("/v1/spaces").json().get("items", []):\n')
        new_lines.append('        jm_client.delete(f"/v1/spaces/{sp[\'id\']}")\n')
        new_lines.append('        _time.sleep(0.5)\n')
    new_lines.append(line)

with open(path, "w") as f:
    f.writelines(new_lines)
print("Fixed — added cleanup before space creation")
