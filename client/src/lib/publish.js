const workflow = `name: Check application
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - run: docker build -t application .
      - name: Run project test suites
        run: |
          python - <<'PY'
          import json, pathlib, subprocess
          path = pathlib.Path("devforge.tests.json")
          suites = json.loads(path.read_text()) if path.exists() else {}
          for name in ("unit", "integration"):
              args = suites.get(name)
              if args is None:
                  print(f"{name} tests skipped (no command configured)")
                  continue
              subprocess.run(["docker", "run", "--rm", "--network", "none",
                              "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                              "--entrypoint", args[0], "application", *args[1:]],
                             timeout=120, check=True)
          PY
      - run: |
          docker run --name app -d -p 127.0.0.1:8080:8080 application
          curl --fail --retry 15 --retry-delay 2 --retry-connrefused http://127.0.0.1:8080/
      - if: failure()
        run: docker logs app
`;

export function releaseFiles(files, name, database) {
  const entries = files.filter(({ path }) =>
    !/(^|\x2f)(\.env(?!\.example$)|\.git(?:hub)?\x2f|\.npmrc$|id_rsa$)|\.(pem|key|p12)$/i.test(path)
  );
  const service = name.toLowerCase().replace(/[^a-z0-9-]/g, '-').slice(0, 42);
  const blueprint = [
    'services:', '  - type: web', '    name: app-' + service,
    '    runtime: docker', '    healthCheckPath: /', '    autoDeployTrigger: checksPass',
    '    envVars:', '      - key: PORT', '        value: "8080"',
  ];
  if (database) blueprint.push(
    '      - key: DATABASE_URL', '        fromDatabase:', '          name: db-' + service,
    '          property: connectionString', 'databases:', '  - name: db-' + service
  );
  return [
    ...entries.filter(f => f.path !== 'render.yaml'),
    { path: 'render.yaml', content: blueprint.join('\n') + '\n' },
    { path: '.github/workflows/check.yml', content: workflow },
  ];
}

export async function publish(token, name, files, created, onCreated) {
  async function github(path, body) {
    const response = await fetch('https://api.github.com' + path, {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'GitHub request failed');
    return data;
  }
  const repo = created || await github('/user/repos', { name, private: true, auto_init: true });
  onCreated(repo);
  const base = '/repos/' + repo.full_name;
  const parent = await github(base + '/commits/' + encodeURIComponent(repo.default_branch));
  const tree = await github(base + '/git/trees', {
    tree: files.map(({ path, content }) => ({ path, content, type: 'blob', mode: '100644' })),
  });
  const message = 'Add ' + name + ' application, Docker checks and Render deployment';
  const commit = await github(base + '/git/commits', { message, tree: tree.sha, parents: [parent.sha] });
  const branch = 'devforge-' + commit.sha.slice(0, 12);
  await github(base + '/git/refs', { ref: 'refs/heads/' + branch, sha: commit.sha });
  return github(base + '/pulls', { title: message, head: branch, base: repo.default_branch });
}
