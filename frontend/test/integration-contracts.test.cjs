const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "../../..");
const frontend = fs.readFileSync(path.join(root, "frontend", "index.html"), "utf8");
const theme = fs.readFileSync(path.join(root, "frontend", "theme.css"), "utf8");
const backendMain = fs.readFileSync(path.join(root, "backend", "main.py"), "utf8");
const backendAuth = fs.readFileSync(path.join(root, "backend", "auth.py"), "utf8");
const backendDatabase = fs.readFileSync(path.join(root, "backend", "database.py"), "utf8");

test("Vite-served app loads the current animated theme", () => {
  assert.match(frontend, /href=["']\/theme\.css["']/);
  assert.match(theme, /linear-gradient/);
  assert.match(theme, /@keyframes pageEnter/);
  assert.match(theme, /prefers-reduced-motion/);
});

test("frontend config uses Vite-injected public Supabase and API settings", () => {
  assert.match(frontend, /%VITE_SUPABASE_URL%/);
  assert.match(frontend, /%VITE_SUPABASE_PUBLISHABLE_KEY%/);
  assert.match(frontend, /%VITE_API_BASE%/);
  assert.match(frontend, /window\.supabase\.createClient\(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY\)/);
  assert.doesNotMatch(frontend, /SUPABASE_SERVICE_ROLE_KEY|NVIDIA_API_KEY/);
});

test("signup, login, persisted sessions, and signed-out UI state are wired", () => {
  assert.match(frontend, /sb\.auth\.signUp\(/);
  assert.match(frontend, /sb\.auth\.signInWithPassword\(/);
  assert.match(frontend, /sb\.auth\.getSession\(/);
  assert.match(frontend, /sb\.auth\.onAuthStateChange\(/);
  assert.match(frontend, /document\.getElementById\("app"\)\.style\.display="none";\s*document\.getElementById\("loginScreen"\)\.style\.display="grid";/);
});

test("frontend API requests include the current Supabase access token", () => {
  assert.match(frontend, /Authorization["']\s*:\s*["']Bearer ["']\s*\+\s*session\.access_token/);
  assert.match(frontend, /if\(!session\?\.access_token\)throw new Error\("Please sign in again\."\)/);
});

test("FastAPI accepts the configured Vite origin and binds each request JWT", () => {
  assert.match(backendMain, /http:\/\/127\.0\.0\.1:5500/);
  assert.match(backendMain, /http:\/\/localhost:5500/);
  assert.match(backendMain, /set_request_access_token\(access_token or None\)/);
  assert.match(backendMain, /reset_request_access_token\(context_token\)/);
});

test("backend verifies Supabase users and applies their JWT to PostgREST", () => {
  assert.match(backendAuth, /client\.auth\.get_user\(token\)/);
  assert.match(backendDatabase, /client\.postgrest\.auth\(access_token\)/);
  assert.match(backendDatabase, /SUPABASE_ANON_KEY.*SUPABASE_PUBLISHABLE_KEY/s);
  assert.match(backendDatabase, /SUPABASE_SERVICE_ROLE_KEY/);
});
