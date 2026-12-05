
/* ==========================================================
   IMPORTPROFIT AI — COMPLETE FRONTEND CONTROLLER
   ========================================================== */

/*
  SECURITY CONFIGURATION

  1. SUPABASE_URL:
     Your Supabase project URL.

  2. SUPABASE_ANON_KEY:
     Your Supabase public anon/publishable key only.
     NEVER place service-role keys, database passwords,
     or AI API keys in this frontend.

  3. API_BASE:
     The address of your FastAPI backend.

  The frontend will not expose the dashboard without a
  valid authenticated Supabase session.
*/

const CONFIG = Object.freeze({
  SUPABASE_URL: "https://xzymtiadoctkzivtpyqh.supabase.co",
  SUPABASE_ANON_KEY: "sb_publishable_1wMtbttaa8Ag3HSO25CNlQ_oKdhkwD7",
  API_BASE: "http://127.0.0.1:8000/api"
});

/* ==========================================================
   GLOBAL STATE
   ========================================================== */

let supabaseClient = null;
let currentUser = null;
let currentSession = null;
let authMode = "signin";
let toastTimeout = null;

const $ = (id) => document.getElementById(id);

const money = (value) => {
  const number = Number(value || 0);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2
  }).format(number);
};

const number = (value) => Number(value || 0);

function showToast(message) {
  const toast = $("toast");
  if (!toast) return;

  toast.textContent = message;
  toast.classList.add("show");

  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => toast.classList.remove("show"), 3500);
}

function setAuthMessage(message, type = "error") {
  const element = $("authMessage");
  if (!element) return;

  element.textContent = message;
  element.className = "form-message";

  if (type === "success") {
    element.classList.add("success");
  }
}

function setButtonLoading(button, loading, label = "Please wait...") {
  if (!button) return;

  if (loading) {
    button.dataset.originalText = button.textContent;
    button.disabled = true;
    button.textContent = label;
  } else {
    button.disabled = false;
    if (button.dataset.originalText) {
      button.textContent = button.dataset.originalText;
    }
  }
}

function isSupabaseConfigured() {
  return (
    CONFIG.SUPABASE_URL.startsWith("https://") &&
    !CONFIG.SUPABASE_URL.includes("YOUR_SUPABASE") &&
    CONFIG.SUPABASE_ANON_KEY.length > 20 &&
    !CONFIG.SUPABASE_ANON_KEY.includes("YOUR_SUPABASE")
  );
}

/* ==========================================================
   AUTHENTICATION
   ========================================================== */

async function initializeAuth() {
  $("authYear").textContent = new Date().getFullYear();

  if (!isSupabaseConfigured()) {
    showLogin();
    setAuthMessage(
      "Authentication is not configured yet. Set the Supabase URL and public key in app.js."
    );
    $("authSubmit").disabled = true;
    return;
  }

  if (!window.supabase) {
    showLogin();
    setAuthMessage("Supabase authentication library failed to load.");
    return;
  }

  supabaseClient = window.supabase.createClient(
    CONFIG.SUPABASE_URL,
    CONFIG.SUPABASE_ANON_KEY,
    {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true
      }
    }
  );

  try {
    const { data, error } = await supabaseClient.auth.getSession();

    if (error) throw error;

    currentSession = data.session;
    currentUser = data.session?.user || null;

    if (currentSession && currentUser) {
      showApp();
    } else {
      showLogin();
    }
  } catch (error) {
    console.error("Authentication initialization error:", error);
    showLogin();
    setAuthMessage("Unable to verify your session. Please sign in again.");
  }

  supabaseClient.auth.onAuthStateChange((event, session) => {
    currentSession = session;
    currentUser = session?.user || null;

    if (event === "SIGNED_IN" && session) {
      showApp();
    }

    if (event === "SIGNED_OUT") {
      showLogin();
    }

    if (event === "TOKEN_REFRESHED" && session) {
      currentSession = session;
    }
  });
}

function showLogin() {
  $("authScreen").classList.remove("hidden");
  $("appShell").classList.add("hidden");
}

function showApp() {
  if (!currentUser || !currentSession) {
    showLogin();
    return;
  }

  $("authScreen").classList.add("hidden");
  $("appShell").classList.remove("hidden");

  const email = currentUser.email || "Account";
  const initial = email.charAt(0).toUpperCase();

  $("profileEmail").textContent = email;
  $("profileInitial").textContent = initial;
  $("topAvatar").textContent = initial;

  updateDate();
  setSystemStatus("Authenticated", "Session active", true);
  navigate("overview");

  refreshDashboard();
}

function setAuthMode(mode) {
  authMode = mode === "signup" ? "signup" : "signin";
  const isSignup = authMode === "signup";
  $("authHeading").textContent = isSignup ? "Create your account." : "Welcome back.";
  $("authSubheading").textContent = isSignup ? "Create a secure account for your private business workspace." : "Sign in to access your business command desk.";
  $("authSubmitText").textContent = isSignup ? "Create account" : "Sign in";
  $("authModeToggle").textContent = isSignup ? "Already have an account? Sign in" : "Create an account";
  $("forgotPassword").classList.toggle("hidden", isSignup);
  $("authPassword").setAttribute("autocomplete", isSignup ? "new-password" : "current-password");
  setAuthMessage("");
}

async function createAccount(email, password) {
  if (!supabaseClient) throw new Error("Supabase is not configured.");
  const { data, error } = await supabaseClient.auth.signUp({ email: email.trim(), password, options: { emailRedirectTo: window.location.origin } });
  if (error) throw error;
  if (data.session && data.user) {
    currentSession = data.session;
    currentUser = data.user;
    showApp();
    return;
  }
  $("authPassword").value = "";
  setAuthMessage("Account created. Check your email to confirm your address, then sign in.", "success");
}

async function login(email, password) {
  if (!supabaseClient) {
    throw new Error("Supabase is not configured.");
  }

  const { data, error } = await supabaseClient.auth.signInWithPassword({
    email: email.trim(),
    password
  });

  if (error) throw error;

  currentSession = data.session;
  currentUser = data.user;
  showApp();
}

async function logout() {
  if (!supabaseClient) {
    showLogin();
    return;
  }

  try {
    const { error } = await supabaseClient.auth.signOut();
    if (error) throw error;

    currentUser = null;
    currentSession = null;
    showLogin();
    setAuthMessage("You have signed out.", "success");
  } catch (error) {
    console.error(error);
    showToast("Sign out failed. Please try again.");
  }
}

async function resetPassword(email) {
  if (!supabaseClient) {
    throw new Error("Supabase is not configured.");
  }

  const { error } = await supabaseClient.auth.resetPasswordForEmail(email.trim(), {
    redirectTo: window.location.origin
  });

  if (error) throw error;
}

/* ==========================================================
   AUTH FORM EVENTS
   ========================================================== */

$("authForm").addEventListener("submit", async (event) => {
  event.preventDefault();

  const email = $("authEmail").value.trim();
  const password = $("authPassword").value;
  const button = $("authSubmit");

  if (!email || !password) {
    setAuthMessage("Enter your email address and password.");
    return;
  }

  setButtonLoading(button, true, "Signing in...");
  setAuthMessage("");

  try {
    if (authMode === "signup") await createAccount(email, password);
    else await login(email, password);
  } catch (error) {
    console.error("Login error:", error);
    setAuthMessage(error.message || "Sign-in failed. Check your credentials.");
  } finally {
    setButtonLoading(button, false);
  }
});

$("authModeToggle").addEventListener("click", () => {
  setAuthMode(authMode === "signup" ? "signin" : "signup");
});

$("togglePassword").addEventListener("click", () => {
  const passwordInput = $("authPassword");
  const isPassword = passwordInput.type === "password";

  passwordInput.type = isPassword ? "text" : "password";
  $("togglePassword").textContent = isPassword ? "Hide" : "Show";
  $("togglePassword").setAttribute(
    "aria-label",
    isPassword ? "Hide password" : "Show password"
  );
});

$("forgotPassword").addEventListener("click", async () => {
  const email = $("authEmail").value.trim();

  if (!email) {
    setAuthMessage("Enter your email first to request a password reset.");
    $("authEmail").focus();
    return;
  }

  try {
    await resetPassword(email);
    setAuthMessage("If the account exists, a password reset email has been sent.", "success");
  } catch (error) {
    console.error(error);
    setAuthMessage("Password reset could not be requested.");
  }
});

$("logoutButton").addEventListener("click", logout);
$("settingsLogout").addEventListener("click", logout);

/* ==========================================================
   API SECURITY / REQUEST HELPER
   ========================================================== */

async function getAccessToken() {
  if (!supabaseClient) {
    throw new Error("Authentication is not configured.");
  }

  const { data, error } = await supabaseClient.auth.getSession();

  if (error) throw error;

  const session = data.session;
  if (!session?.access_token) {
    throw new Error("Your session has expired. Please sign in again.");
  }

  currentSession = session;
  return session.access_token;
}

async function apiRequest(path, options = {}) {
  const token = await getAccessToken();

  const headers = {
    "Authorization": `Bearer ${token}`,
    "Accept": "application/json",
    ...(options.headers || {})
  };

  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${CONFIG.API_BASE}${path}`, {
    ...options,
    headers,
    credentials: "omit"
  });

  if (response.status === 401) {
    await logout();
    throw new Error("Session expired. Please sign in again.");
  }

  if (!response.ok) {
    const errorText = await response.text().catch(() => "");
    throw new Error(errorText || `Request failed (${response.status}).`);
  }

  if (response.status === 204) return null;

  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return response.json();
  }

  return response.text();
}

async function apiGet(path) {
  return apiRequest(path, { method: "GET" });
}

async function apiPost(path, body) {
  return apiRequest(path, {
    method: "POST",
    body: JSON.stringify(body)
  });
}

/* ==========================================================
   NAVIGATION
   ========================================================== */

const pageNames = {
  overview: "Overview",
  agents: "AI Agents",
  website: "Website Manager",
  products: "Products",
  market: "Market Intelligence",
  inventory: "Inventory",
  customers: "Customers",
  finance: "Financial Advisor",
  imports: "Import Costing",
  pricing: "Pricing Calculator",
  approvals: "Approval Center",
  activity: "Activity Log",
  settings: "Settings"
};

function navigate(pageName) {
  if (!currentUser || !currentSession) { showLogin(); return; }
  if (!pageNames[pageName]) return;

  document.querySelectorAll(".page").forEach((page) => {
    page.classList.remove("active");
  });

  const targetPage = $(`page-${pageName}`);
  if (targetPage) targetPage.classList.add("active");

  document.querySelectorAll(".nav-item").forEach((button) => {
    button.classList.toggle("active", button.dataset.page === pageName);
  });

  $("currentSection").textContent = pageNames[pageName];

  $("sidebar").classList.remove("open");

  window.scrollTo({
    top: 0,
    behavior: "smooth"
  });

  if (pageName === "products") loadProducts();
  if (pageName === "inventory") loadInventory();
  if (pageName === "customers") loadCustomers();
  if (pageName === "approvals") loadApprovals();
  if (pageName === "activity") loadActivity();
}

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => navigate(button.dataset.page));
});

document.querySelectorAll("[data-goto]").forEach((button) => {
  button.addEventListener("click", () => navigate(button.dataset.goto));
});

$("mobileMenu").addEventListener("click", () => {
  $("sidebar").classList.toggle("open");
});

$("notificationButton").addEventListener("click", () => navigate("approvals"));

/* ==========================================================
   DATE / STATUS
   ========================================================== */

function updateDate() {
  const now = new Date();

  $("currentDate").textContent = now.toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric"
  });
}

function setSystemStatus(title, subtitle, healthy = false) {
  $("systemStatusText").textContent = title;
  $("systemStatusSub").textContent = subtitle;
  $("systemDot").style.background = healthy ? "#39845c" : "#d9a34c";
}

/* ==========================================================
   DASHBOARD
   ========================================================== */

async function refreshDashboard() {
  setSystemStatus("Loading data", "Updating overview", false);

  try {
    const data = await apiGet("/dashboard");

    $("totalCapital").textContent = money(data.total_capital);
    $("inventoryValue").textContent = money(data.inventory_value);
    $("revenue").textContent = money(data.revenue);
    $("netProfit").textContent = money(data.net_profit);

    if (data.briefing) {
      $("briefingTitle").textContent = data.briefing.title || "Business briefing";
      $("briefingText").textContent = data.briefing.text || data.briefing.content || "";
      $("briefingTime").textContent = data.briefing.updated_at
        ? new Date(data.briefing.updated_at).toLocaleString("en-IN")
        : "Latest report";
    }

    if (typeof data.pending_approvals === "number") {
      updateApprovalCount(data.pending_approvals);
    }

    if (data.website_agent) {
      setAgentStatus("website", data.website_agent.status);
    }

    if (data.financial_agent) {
      setAgentStatus("financial", data.financial_agent.status);
    }

    setSystemStatus("Connected", "Business data updated", true);
  } catch (error) {
    console.warn("Dashboard API unavailable:", error.message);
    setSystemStatus("Backend offline", "API connection unavailable", false);
  }

  loadActivityPreview();
}

$("refreshDashboard").addEventListener("click", async () => {
  await refreshDashboard();
  showToast("Overview refresh completed.");
});

$("generateBriefing").addEventListener("click", async () => {
  const button = $("generateBriefing");
  button.disabled = true;
  button.textContent = "Generating...";

  try {
    const result = await apiPost("/finance/briefing", {});
    $("briefingTitle").textContent = result.title || "Your business briefing";
    $("briefingText").textContent = result.text || result.content || "Briefing generated.";
    $("briefingTime").textContent = new Date().toLocaleString("en-IN");
    showToast("Briefing generated.");
  } catch (error) {
    showToast(error.message || "Unable to generate briefing.");
  } finally {
    button.disabled = false;
    button.textContent = "Generate briefing ↗";
  }
});

function setAgentStatus(agent, status) {
  const normalized = String(status || "inactive").toLowerCase();

  const ids = agent === "website"
    ? ["websiteAgentStatus", "websiteStatusDetail"]
    : ["financialAgentStatus", "financeStatusDetail"];

  ids.forEach((id) => {
    const element = $(id);
    if (!element) return;

    element.textContent = normalized;
    element.classList.remove("status-idle", "status-active", "status-error");

    if (["active", "running", "online"].includes(normalized)) {
      element.classList.add("status-active");
    } else if (["error", "failed"].includes(normalized)) {
      element.classList.add("status-error");
    } else {
      element.classList.add("status-idle");
    }
  });
}

/* ==========================================================
   IMPORT LANDED COST CALCULATOR
   ========================================================== */

$("importCostForm").addEventListener("submit", async (event) => {
  event.preventDefault();

  const quantity = number($("importQuantity").value);
  const purchase = number($("purchaseCost").value);
  const international = number($("internationalShipping").value);
  const customs = number($("customsCost").value);
  const local = number($("localTransport").value);
  const other = number($("otherImportCost").value);

  if (quantity <= 0) {
    showToast("Quantity must be greater than zero.");
    return;
  }

  const total = purchase + international + customs + local + other;
  const perUnit = total / quantity;

  const result = $("importCostResult");
  result.classList.remove("hidden");

  result.innerHTML = `
    <h3>Landed cost analysis</h3>
    <p>${escapeHtml($("importName").value || "Import batch")}</p>
    <div class="result-big">${money(total)}</div>
    <p>Total landed cost for ${quantity.toLocaleString("en-IN")} units</p>
    <div class="result-details">
      <div><span>Cost per unit</span><strong>${money(perUnit)}</strong></div>
      <div><span>Purchase cost</span><strong>${money(purchase)}</strong></div>
      <div><span>International shipping</span><strong>${money(international)}</strong></div>
      <div><span>Customs / duties</span><strong>${money(customs)}</strong></div>
      <div><span>Local transport</span><strong>${money(local)}</strong></div>
      <div><span>Other costs</span><strong>${money(other)}</strong></div>
    </div>
  `;

  showToast("Landed cost calculated.");

  // Optional save to backend when endpoint exists.
  try {
    await apiPost("/imports/calculate", {
      import_name: $("importName").value,
      quantity,
      purchase_cost: purchase,
      international_shipping: international,
      customs_cost: customs,
      local_transport: local,
      other_costs: other,
      total_landed_cost: total,
      landed_cost_per_unit: perUnit
    });
  } catch (error) {
    console.info("Import result is calculated locally; backend save unavailable.", error.message);
  }
});

/* ==========================================================
   PRICING CALCULATOR
   ========================================================== */

$("pricingForm").addEventListener("submit", (event) => {
  event.preventDefault();

  const cost = number($("priceUnitCost").value);
  const quantity = number($("priceQuantity").value);
  const price = number($("sellingPrice").value);
  const extraCost = number($("additionalSellingCost").value);

  if (quantity <= 0) {
    showToast("Quantity must be greater than zero.");
    return;
  }

  const profitPerUnit = price - cost - extraCost;
  const totalProfit = profitPerUnit * quantity;
  const margin = price > 0 ? (profitPerUnit / price) * 100 : 0;
  const markup = cost > 0 ? (profitPerUnit / cost) * 100 : 0;

  const result = $("pricingResult");
  result.classList.remove("hidden");

  result.innerHTML = `
    <h3>Pricing analysis</h3>
    <div class="result-big">${money(totalProfit)}</div>
    <p>Estimated profit for ${quantity.toLocaleString("en-IN")} units at ${money(price)} each.</p>
    <div class="result-details">
      <div><span>Profit per unit</span><strong>${money(profitPerUnit)}</strong></div>
      <div><span>Profit margin</span><strong>${margin.toFixed(2)}%</strong></div>
      <div><span>Markup on landed cost</span><strong>${markup.toFixed(2)}%</strong></div>
      <div><span>Total revenue</span><strong>${money(price * quantity)}</strong></div>
      <div><span>Total landed cost</span><strong>${money(cost * quantity)}</strong></div>
      <div><span>Extra selling costs</span><strong>${money(extraCost * quantity)}</strong></div>
    </div>
  `;

  renderPriceScenarios(cost, quantity, extraCost, price);
});

function renderPriceScenarios(cost, quantity, extraCost, currentPrice) {
  const table = $("priceScenarioTable");
  const prices = new Set([
    currentPrice,
    cost * 1.1,
    cost * 1.2,
    cost * 1.3,
    cost * 1.5,
    cost * 2
  ]);

  const scenarios = [...prices]
    .filter((p) => Number.isFinite(p) && p >= 0)
    .sort((a, b) => a - b);

  table.innerHTML = scenarios.map((price) => {
    const unitProfit = price - cost - extraCost;
    const totalProfit = unitProfit * quantity;
    const margin = price > 0 ? (unitProfit / price) * 100 : 0;
    const markup = cost > 0 ? (unitProfit / cost) * 100 : 0;

    return `
      <tr>
        <td>${money(price)}</td>
        <td>${money(unitProfit)}</td>
        <td>${money(totalProfit)}</td>
        <td>${margin.toFixed(1)}%</td>
        <td>${markup.toFixed(1)}%</td>
      </tr>
    `;
  }).join("");
}

/* ==========================================================
   PRODUCTS
   ========================================================== */


let editingProductId = null;

$("productDraftForm").addEventListener("submit", async (event) => {
  event.preventDefault();

  const product = {
    name: $("productName").value.trim(),
    category: $("productCategory").value.trim(),
    selling_price: number($("productPrice").value),
    stock_quantity: number($("productStock").value),
    description: $("productSpecs").value.trim()
  };

  if (!product.name) {
    showToast("Product name is required.");
    return;
  }

  try {
    if (editingProductId) {
      await apiRequest(`/products/${editingProductId}`, {
        method: "PUT",
        body: JSON.stringify(product)
      });

      showToast("Product updated successfully.");
      editingProductId = null;
    } else {
      await apiPost("/products", product);
      showToast("Product added successfully.");
    }

    event.target.reset();
    loadProducts();

  } catch (error) {
    showToast(error.message || "Unable to save product.");
  }
});



async function loadProducts() {
  const tbody = $("productsTable");
  if (!tbody) return;

  try {
    const products = await apiGet("/products");

    if (!Array.isArray(products) || products.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" class="table-empty">No products added yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = products.map((product) => `
      <tr>
        <td>${escapeHtml(product.name || product.title || "")}</td>
        <td>${escapeHtml(product.category || "")}</td>
        <td>${money(product.selling_price)}</td>
        <td>${number(product.stock_quantity).toLocaleString("en-IN")}</td>
        <td>${escapeHtml(product.status || "Draft")}</td>
        <td>
          <button type="button" onclick="editProduct('${escapeHtml(product.id)}')">Edit</button>
          <button type="button" onclick="deleteProduct('${escapeHtml(product.id)}')">Delete</button>
        </td>
      </tr>
    `).join("");

  } catch (error) {
    console.error("Product loading failed:", error);
    tbody.innerHTML = `<tr><td colspan="6" class="table-empty">Product data unavailable.</td></tr>`;
  }
}

async function editProduct(productId) {
  try {
    const product = await apiGet(`/products/${productId}`);

    editingProductId = productId;

    $("productName").value = product.name || "";
    $("productCategory").value = product.category || "";
    $("productPrice").value = product.selling_price || 0;
    $("productStock").value = product.stock_quantity || 0;
    $("productSpecs").value = product.description || "";
    navigate("website");

    $("productDraftForm").scrollIntoView({
      behavior: "smooth",
      block: "center"
    });

    showToast("Edit the product and click Save product draft.");

  } catch (error) {
    showToast(error.message || "Unable to load product.");
  }
}

async function deleteProduct(productId) {
  if (!confirm("Are you sure you want to delete this product?")) {
    return;
  }

  try {
    await apiRequest(`/products/${productId}`, {
      method: "DELETE"
    });

    showToast("Product deleted successfully.");
    loadProducts();

  } catch (error) {
    showToast(error.message || "Unable to delete product.");
  }
}

window.editProduct = editProduct;
window.deleteProduct = deleteProduct;



$("reloadProducts").addEventListener("click", loadProducts);

/* ==========================================================
   INVENTORY
   ========================================================== */

async function loadInventory() {
  const tbody = $("inventoryTable");

  try {
    const data = await apiGet("/inventory");
    const inventory = Array.isArray(data) ? data : (data.items || []);

    const itemCount = inventory.length;
    const totalQuantity = inventory.reduce((sum, item) => sum + number(item.quantity), 0);
    const totalValue = inventory.reduce((sum, item) => sum + number(item.quantity) * number(item.unit_cost), 0);
    const lowStock = inventory.filter((item) => number(item.quantity) <= number(item.reorder_level || 5)).length;

    $("stockItemCount").textContent = itemCount.toLocaleString("en-IN");
    $("stockTotalQuantity").textContent = totalQuantity.toLocaleString("en-IN");
    $("stockTotalValue").textContent = money(totalValue);
    $("lowStockCount").textContent = lowStock.toLocaleString("en-IN");

    if (!inventory.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="table-empty">Inventory is empty.</td></tr>`;
      return;
    }

    tbody.innerHTML = inventory.map((item) => `
      <tr>
        <td>${escapeHtml(item.product_name || item.name || "")}</td>
        <td>${escapeHtml(item.sku || "—")}</td>
        <td>${number(item.quantity).toLocaleString("en-IN")}</td>
        <td>${money(item.unit_cost)}</td>
        <td>${money(number(item.quantity) * number(item.unit_cost))}</td>
      </tr>
    `).join("");
  } catch (error) {
    tbody.innerHTML = `<tr><td colspan="5" class="table-empty">Backend not connected. Inventory data is unavailable.</td></tr>`;
  }
}

/* ==========================================================
   CUSTOMERS
   ========================================================== */

$("addCustomerButton").addEventListener("click", () => {
  $("modalBackdrop").classList.remove("hidden");
  $("customerName").focus();
});

$("modalClose").addEventListener("click", closeCustomerModal);

$("modalBackdrop").addEventListener("click", (event) => {
  if (event.target === $("modalBackdrop")) closeCustomerModal();
});

function closeCustomerModal() {
  $("modalBackdrop").classList.add("hidden");
}

$("customerForm").addEventListener("submit", async (event) => {
  event.preventDefault();

  const customer = {
    name: $("customerName").value.trim(),
    business_name: $("customerBusiness").value.trim(),
    contact: $("customerContact").value.trim(),
    notes: $("customerNotes").value.trim()
  };

  try {
    await apiPost("/customers", customer);
    event.target.reset();
    closeCustomerModal();
    showToast("Customer saved.");
    loadCustomers();
  } catch (error) {
    showToast(error.message || "Unable to save customer.");
  }
});

async function loadCustomers() {
  const tbody = $("customersTable");

  try {
    const customers = await apiGet("/customers");

    if (!Array.isArray(customers) || customers.length === 0) {
      tbody.innerHTML = `<tr><td colspan="4" class="table-empty">No customer records.</td></tr>`;
      return;
    }

    tbody.innerHTML = customers.map((customer) => `
      <tr>
        <td>${escapeHtml(customer.name || "")}</td>
        <td>${escapeHtml(customer.business_name || "")}</td>
        <td>${escapeHtml(customer.contact || "")}</td>
        <td>${escapeHtml(customer.notes || "")}</td>
      </tr>
    `).join("");
  } catch (error) {
    tbody.innerHTML = `<tr><td colspan="4" class="table-empty">Backend not connected. Customer data is unavailable.</td></tr>`;
  }
}

/* ==========================================================
   FINANCIAL AI CHAT
   ========================================================== */

$("financeChatForm").addEventListener("submit", async (event) => {
  event.preventDefault();

  const question = $("financeQuestion").value.trim();
  if (!question) return;

  appendChatMessage("user", question);
  $("financeQuestion").value = "";

  const sendButton = event.target.querySelector("button");
  setButtonLoading(sendButton, true, "Thinking...");

  try {
    const result = await apiPost("/finance/chat", { question });

    appendChatMessage(
      "ai",
      result.answer || result.response || result.reply || result.error || "No response content was returned."
    );
  } catch (error) {
    appendChatMessage(
      "ai",
      "The financial AI backend is not connected yet. Your question has not been analyzed. Once the backend and AI service are configured, I can analyze your business records and answer this question."
    );
  } finally {
    setButtonLoading(sendButton, false);
  }
});

function appendChatMessage(role, content) {
  const container = $("financeChat");
  const isUser = role === "user";

  const message = document.createElement("div");
  message.className = `chat-message ${isUser ? "user-message" : "ai-message"}`;

  const avatar = document.createElement("div");
  avatar.className = "chat-avatar";
  avatar.textContent = isUser ? "U" : "₹";

  const bubble = document.createElement("div");
  bubble.className = "chat-bubble";

  const strong = document.createElement("strong");
  strong.textContent = isUser ? "You" : "Financial Advisor";

  const paragraph = document.createElement("p");
  paragraph.textContent = content;

  bubble.append(strong, paragraph);
  message.append(avatar, bubble);
  container.appendChild(message);

  container.scrollTop = container.scrollHeight;
}

/* ==========================================================
   MARKET RESEARCH
   ========================================================== */

$("marketForm").addEventListener("submit", async (event) => {
  event.preventDefault();

  const query = $("marketQuery").value.trim();
  if (!query) return;

  const resultBox = $("marketResult");
  resultBox.classList.remove("hidden");
  resultBox.textContent = "Sending research request...";

  try {
    const result = await apiPost("/market/research", { query });
    resultBox.innerHTML = `
      <h3>Research response</h3>
      <p>${escapeHtml(result.summary || result.answer || "Research request received.")}</p>
    `;

    showToast("Market research request submitted.");
  } catch (error) {
    resultBox.textContent = "Market research backend is not connected yet. No research was completed.";
  }
});

/* ==========================================================
   WEBSITE HEALTH
   ========================================================== */

$("saveWebsite").addEventListener("click", async () => {
  const url = $("businessWebsite").value.trim();

  if (!isValidUrl(url)) {
    showToast("Enter a valid website URL, including https://");
    return;
  }

  try {
    await apiPost("/website/configure", { url });
    showToast("Website address saved.");
  } catch (error) {
    showToast("Website configuration backend is not connected.");
  }
});

$("checkWebsite").addEventListener("click", async () => {
  const url = $("businessWebsite").value.trim();
  const resultBox = $("websiteResult");

  if (!isValidUrl(url)) {
    showToast("Enter a valid website URL.");
    return;
  }

  resultBox.classList.remove("hidden");
  resultBox.textContent = "Checking website through backend...";

  try {
    const result = await apiPost("/website/health-check", { url });
    resultBox.innerHTML = `
      <h3>Website health result</h3>
      <p>${escapeHtml(result.status || "Check completed")}</p>
      <p>${escapeHtml(result.message || "")}</p>
    `;
    } catch (error) {
    console.error("Website health check failed:", error);
    resultBox.textContent = "Error: " + (error.message || String(error));
  }
});

/* ==========================================================
   APPROVAL CENTER
   ========================================================== */

function updateApprovalCount(count) {
  const value = Math.max(0, number(count));
  $("approvalCount").textContent = value;
  $("approvalButtonCount").textContent = value;
}

async function loadApprovals() {
  const container = $("approvalList");

  try {
    const approvals = await apiGet("/approvals");

    if (!Array.isArray(approvals) || approvals.length === 0) {
      renderEmpty(container, "✓", "No pending approvals", "There are no actions waiting for your decision.");
      updateApprovalCount(0);
      return;
    }

    updateApprovalCount(approvals.length);

    container.innerHTML = approvals.map((item) => `
      <article class="approval-item" data-approval-id="${escapeHtml(item.id)}">
        <div>
          <strong>${escapeHtml(item.title || item.action || "Action requires approval")}</strong>
          <p>${escapeHtml(item.reason || item.description || "")}</p>
          <small>${escapeHtml(item.created_at || "")}</small>
        </div>
        <div class="approval-actions">
          <button class="button button-outline approval-reject" data-id="${escapeHtml(item.id)}">Reject</button>
          <button class="button button-primary approval-accept" data-id="${escapeHtml(item.id)}">Approve</button>
        </div>
      </article>
    `).join("");

    container.querySelectorAll(".approval-accept").forEach((button) => {
      button.addEventListener("click", () => processApproval(button.dataset.id, "approve"));
    });

    container.querySelectorAll(".approval-reject").forEach((button) => {
      button.addEventListener("click", () => processApproval(button.dataset.id, "reject"));
    });
  } catch (error) {
    renderEmpty(container, "✓", "Approval service unavailable", "Connect the backend to load pending decisions.");
  }
}

async function processApproval(id, decision) {
  if (!id) return;

  const confirmText = decision === "approve"
    ? "Approve this action? This may execute a business operation."
    : "Reject this action?";

  if (!window.confirm(confirmText)) return;

  try {
    await apiPost(`/approvals/${encodeURIComponent(id)}/${decision}`, {});
    showToast(`Action ${decision}d.`);
    loadApprovals();
  } catch (error) {
    showToast("Approval could not be processed. Backend unavailable.");
  }
}

/* ==========================================================
   ACTIVITY
   ========================================================== */

async function loadActivity() {
  const container = $("fullActivityList");

  try {
    const events = await apiGet("/activity");

    if (!Array.isArray(events) || events.length === 0) {
      renderEmpty(container, "◷", "No activity recorded", "Business events and agent actions will appear here.");
      return;
    }

    container.innerHTML = events.map((event) => `
      <article class="activity-entry">
        <span class="activity-marker"></span>
        <div>
          <strong>${escapeHtml(event.title || event.action || "Business event")}</strong>
          <p>${escapeHtml(event.description || "")}</p>
          <small>${escapeHtml(event.created_at || "")}</small>
        </div>
      </article>
    `).join("");
  } catch (error) {
    renderEmpty(container, "◷", "Activity service unavailable", "Connect the backend to load the activity log.");
  }
}

async function loadActivityPreview() {
  const container = $("activityList");

  try {
    const events = await apiGet("/activity?limit=4");

    if (!Array.isArray(events) || events.length === 0) {
      renderEmpty(container, "◷", "No recorded activity", "Agent actions and business updates will be logged here.");
      return;
    }

    container.innerHTML = events.slice(0, 4).map((event) => `
      <article class="activity-entry">
        <span class="activity-marker"></span>
        <div>
          <strong>${escapeHtml(event.title || event.action || "Business event")}</strong>
          <p>${escapeHtml(event.description || "")}</p>
          <small>${escapeHtml(event.created_at || "")}</small>
        </div>
      </article>
    `).join("");
  } catch (error) {
    renderEmpty(container, "◷", "No recorded activity", "Activity will appear after backend integration.");
  }
}

$("reloadActivity").addEventListener("click", loadActivity);

/* ==========================================================
   EMERGENCY STOP
   ========================================================== */

$("emergencyStop").addEventListener("click", async () => {
  const confirmed = window.confirm(
    "Emergency stop: stop both AI agents and scheduled operations? This will send a stop request to the backend."
  );

  if (!confirmed) return;

  try {
    await apiPost("/agents/emergency-stop", {
      stop_all: true,
      reason: "Owner emergency stop"
    });

    setAgentStatus("website", "inactive");
    setAgentStatus("financial", "inactive");
    showToast("Emergency stop request sent.");
  } catch (error) {
    showToast("Emergency stop API is not connected. No stop command was confirmed.");
  }
});

/* ==========================================================
   UTILITY FUNCTIONS
   ========================================================== */

function renderEmpty(container, icon, title, description) {
  if (!container) return;

  container.innerHTML = `
    <div class="empty-icon">${escapeHtml(icon)}</div>
    <strong>${escapeHtml(title)}</strong>
    <p>${escapeHtml(description)}</p>
  `;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => {
    const replacements = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    };
    return replacements[char];
  });
}

function isValidUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:";
  } catch {
    return false;
  }
}

/* ==========================================================
   INITIALIZATION
   ========================================================== */

document.addEventListener("DOMContentLoaded", () => {
  updateDate();
  initializeAuth();
});
