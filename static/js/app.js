/**
 * EcoTrack Carbon Coach — Frontend JavaScript
 *
 * Pure Vanilla JS, zero dependencies.
 *
 * Key accessibility features:
 *   - 150ms debounce on all simulator slider events (prevents API spam)
 *   - aria-live="polite" region wraps the simulated total (screen reader announces updates)
 *   - Full keyboard navigability
 */

/* ====================================================================
   UTILITIES
   ==================================================================== */

/**
 * Debounce — delays invoking `fn` until `ms` milliseconds have elapsed
 * since the last invocation.  Uses setTimeout internally.
 *
 * @param {Function} fn   - The function to debounce
 * @param {number}   ms   - Delay in milliseconds
 * @returns {Function}    - Debounced wrapper
 */
function debounce(fn, ms) {
  let timerId = null;
  return function (...args) {
    if (timerId !== null) {
      clearTimeout(timerId);
    }
    timerId = setTimeout(() => {
      timerId = null;
      fn.apply(this, args);
    }, ms);
  };
}

/**
 * Show a dismissable alert in #status-region.
 */
function showAlert(message, type) {
  const region = document.getElementById('status-region');
  if (!region) return;
  const id = 'alert-' + Date.now();
  region.innerHTML =
    '<div class="alert alert-' + type + '" id="' + id + '" role="alert">' +
      '<span>' + escapeHtml(message) + '</span>' +
    '</div>';
  // Auto-dismiss after 6s
  setTimeout(() => {
    const el = document.getElementById(id);
    if (el) el.remove();
  }, 6000);
}

/**
 * Minimal HTML escaping to prevent XSS in dynamic content.
 */
function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

/**
 * POST JSON to a route and return parsed response + ok flag.
 */
async function postJSON(url, data) {
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const json = await res.json();
    return { ok: res.ok, status: res.status, data: json };
  } catch (err) {
    return { ok: false, status: 0, data: { error: 'Network error. Is the server running?' } };
  }
}

/**
 * GET JSON from a route.
 */
async function getJSON(url) {
  try {
    const res = await fetch(url, {
      headers: { 'Accept': 'application/json' },
    });
    const json = await res.json();
    return { ok: res.ok, status: res.status, data: json };
  } catch (err) {
    return { ok: false, status: 0, data: { error: 'Network error. Is the server running?' } };
  }
}


/* ====================================================================
   INDEX PAGE — ONBOARDING
   ==================================================================== */

let onboardingStep = 1;
let onboardingData = {
  transit_access: null,
  diet_openness: null,
  wfh_days: null,
  two_wheeler_mileage: null,
};

function setTransit(val) {
  onboardingData.transit_access = val;
  // Update button states
  document.getElementById('transit-yes').classList.toggle('active', val === true);
  document.getElementById('transit-no').classList.toggle('active', val === false);
  document.getElementById('transit-yes').setAttribute('aria-checked', val === true);
  document.getElementById('transit-no').setAttribute('aria-checked', val === false);
  // Enable Next
  document.getElementById('onboarding-next').disabled = false;
}

function setDietOpenness(val) {
  onboardingData.diet_openness = val;
  // Highlight selected radio
  document.querySelectorAll('#q2-group .radio-option').forEach(opt => {
    const input = opt.querySelector('input');
    opt.classList.toggle('selected', input.checked);
  });
  document.getElementById('onboarding-next').disabled = false;
}

function setWfhDays(val) {
  onboardingData.wfh_days = parseInt(val, 10);
  document.getElementById('onboarding-next').disabled = false;
}

function updateStepDots() {
  for (let i = 1; i <= 3; i++) {
    const dot = document.getElementById('step-dot-' + i);
    dot.classList.remove('active', 'completed');
    if (i === onboardingStep) dot.classList.add('active');
    else if (i < onboardingStep) dot.classList.add('completed');
    dot.setAttribute('aria-label', 'Step ' + i + ' of 3' + (i === onboardingStep ? ', current' : ''));
  }
}

function showOnboardingStep(step) {
  const q1 = document.getElementById('q1-group');
  const q2 = document.getElementById('q2-group');
  const q3 = document.getElementById('q3-group');
  const mileage = document.getElementById('mileage-group');
  const backBtn = document.getElementById('onboarding-back');
  const nextBtn = document.getElementById('onboarding-next');

  q1.classList.toggle('hidden', step !== 1);
  q2.classList.toggle('hidden', step !== 2);
  q3.classList.toggle('hidden', step !== 3);
  mileage.classList.toggle('hidden', step !== 3);
  backBtn.classList.toggle('hidden', step === 1);

  // Determine if Next should be enabled
  if (step === 1) nextBtn.disabled = onboardingData.transit_access === null;
  else if (step === 2) nextBtn.disabled = !onboardingData.diet_openness;
  else if (step === 3) nextBtn.disabled = onboardingData.wfh_days === null;

  // Change button text on last step
  nextBtn.textContent = step === 3 ? 'Save Profile ✓' : 'Next →';

  updateStepDots();
}

function onboardingNext() {
  if (onboardingStep < 3) {
    onboardingStep++;
    showOnboardingStep(onboardingStep);
  } else {
    submitOnboarding();
  }
}

function onboardingBack() {
  if (onboardingStep > 1) {
    onboardingStep--;
    showOnboardingStep(onboardingStep);
  }
}

async function submitOnboarding() {
  const btn = document.getElementById('onboarding-next');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Saving…';

  // Grab optional mileage
  const mileageInput = document.getElementById('mileage-input');
  if (mileageInput && mileageInput.value) {
    onboardingData.two_wheeler_mileage = parseFloat(mileageInput.value);
  }

  const result = await postJSON('/onboarding', onboardingData);

  if (result.ok) {
    showAlert('Profile saved! Now log your daily activity.', 'success');
    // Transition to log section
    document.getElementById('onboarding-section').classList.add('hidden');
    document.getElementById('log-section').classList.remove('hidden');
  } else {
    showAlert(result.data.error || 'Failed to save profile.', 'error');
    btn.disabled = false;
    btn.textContent = 'Save Profile ✓';
  }
}


/* ====================================================================
   INDEX PAGE — DAILY LOG
   ==================================================================== */

let legCount = 1;

function addTransportLeg() {
  const container = document.getElementById('transport-legs-container');
  const idx = legCount;
  legCount++;

  const legDiv = document.createElement('div');
  legDiv.className = 'transport-leg';
  legDiv.setAttribute('data-leg-index', idx);
  legDiv.innerHTML =
    '<div class="form-group">' +
      '<label for="mode-' + idx + '">Mode</label>' +
      '<select id="mode-' + idx + '" aria-label="Transport mode for trip ' + (idx + 1) + '">' +
        '<option value="" disabled selected>Select…</option>' +
        '<option value="walking">🚶 Walking</option>' +
        '<option value="cycling">🚲 Cycling</option>' +
        '<option value="two_wheeler">🛵 Two-wheeler</option>' +
        '<option value="bus">🚌 Bus</option>' +
        '<option value="train">🚆 Train</option>' +
        '<option value="car">🚗 Car</option>' +
      '</select>' +
    '</div>' +
    '<div class="form-group">' +
      '<label for="dist-' + idx + '">Distance (km)</label>' +
      '<input type="number" id="dist-' + idx + '" placeholder="0" min="0" step="0.5" ' +
             'aria-label="Distance in km for trip ' + (idx + 1) + '">' +
    '</div>' +
    '<button type="button" class="remove-leg-btn" onclick="removeLeg(this)" ' +
            'aria-label="Remove trip ' + (idx + 1) + '">✕</button>';

  container.appendChild(legDiv);
}

function removeLeg(btn) {
  const leg = btn.closest('.transport-leg');
  leg.style.opacity = '0';
  leg.style.transform = 'translateX(20px)';
  leg.style.transition = 'all 0.2s ease';
  setTimeout(() => leg.remove(), 200);
}

function gatherTransportLegs() {
  const legs = [];
  document.querySelectorAll('.transport-leg').forEach(legEl => {
    const idx = legEl.getAttribute('data-leg-index');
    const mode = document.getElementById('mode-' + idx).value;
    const dist = parseFloat(document.getElementById('dist-' + idx).value);
    if (mode && dist > 0) {
      legs.push({ mode: mode, distance_km: dist });
    }
  });
  return legs;
}

// Submit daily log
const logForm = document.getElementById('log-form');
if (logForm) {
  logForm.addEventListener('submit', async function (e) {
    e.preventDefault();

    const btn = document.getElementById('log-submit-btn');
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Calculating…';

    const payload = {};

    // Transport
    const transport = gatherTransportLegs();
    if (transport.length > 0) payload.transport = transport;

    // Electricity
    const elecVal = document.getElementById('electricity-kwh').value;
    if (elecVal) payload.electricity_kwh = parseFloat(elecVal);

    // Diet
    const dietRadio = document.querySelector('input[name="diet"]:checked');
    if (dietRadio) payload.diet = dietRadio.value;

    const result = await postJSON('/log', payload);

    if (result.ok) {
      showAlert('Footprint calculated! Redirecting to dashboard…', 'success');
      setTimeout(() => {
        window.location.href = '/dashboard';
      }, 1200);
    } else {
      showAlert(result.data.error || 'Failed to submit log.', 'error');
      btn.disabled = false;
      btn.textContent = 'Calculate My Footprint →';
    }
  });
}


/* ====================================================================
   DASHBOARD PAGE
   ==================================================================== */

let dashboardBreakdown = null; // Saved for simulator comparisons
let dashboardEntry = null;     // Original log entry for sim base

async function loadDashboard() {
  const loadingEl = document.getElementById('dashboard-loading');
  const emptyEl = document.getElementById('dashboard-empty');
  const contentEl = document.getElementById('dashboard-content');

  if (!loadingEl) return; // Not on dashboard page

  const result = await getJSON('/dashboard');

  loadingEl.classList.add('hidden');

  if (!result.ok) {
    showAlert(result.data.error || 'Failed to load dashboard.', 'error');
    emptyEl.classList.remove('hidden');
    return;
  }

  const d = result.data;

  if (!d.breakdown) {
    // No log for today
    if (d.coach_message) {
      document.getElementById('empty-message').textContent = d.coach_message;
    }
    emptyEl.classList.remove('hidden');
    return;
  }

  // Populate breakdown
  dashboardBreakdown = d.breakdown;
  document.getElementById('dashboard-date').textContent = d.date;
  document.getElementById('total-value').textContent = formatNum(d.breakdown.total);
  document.getElementById('val-transport').textContent = formatNum(d.breakdown.transport);
  document.getElementById('val-electricity').textContent = formatNum(d.breakdown.electricity);
  document.getElementById('val-diet').textContent = formatNum(d.breakdown.diet);

  // Coach message
  if (d.coach_message) {
    document.getElementById('coach-text').textContent = d.coach_message;
  }

  // Reasoning trace
  renderTrace(d.trace || []);

  // Set initial simulator value
  document.getElementById('sim-total-value').textContent = formatNum(d.breakdown.total) + ' kg CO₂e';

  contentEl.classList.remove('hidden');
}

function formatNum(n) {
  if (n === null || n === undefined) return '—';
  return parseFloat(n).toFixed(2);
}


/* ====================================================================
   FEATURE 1: REASONING PANEL
   ==================================================================== */

function renderTrace(trace) {
  const body = document.getElementById('reasoning-body');
  if (!body || trace.length === 0) {
    if (body) body.innerHTML = '<p style="color:var(--neutral-500);font-style:italic;">No trace data available.</p>';
    return;
  }

  const statusConfig = {
    selected:                      { icon: '✅', cls: 'selected',   reason: 'Best impact-to-effort ratio — selected as your top recommendation.' },
    considered:                    { icon: '🔄', cls: 'considered', reason: 'Evaluated but another category scored higher.' },
    no_potential:                  { icon: '⏭️', cls: 'skipped',    reason: 'No meaningful savings available in this category today.' },
    suppressed_recently_improved:  { icon: '⏸️', cls: 'skipped',    reason: 'Skipped — you recently improved in this area.' },
  };

  let html = '';
  // Sort: selected first, then considered, then skipped
  const order = ['selected', 'considered', 'no_potential', 'suppressed_recently_improved'];
  const sorted = [...trace].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));

  sorted.forEach(item => {
    const cfg = statusConfig[item.status] || { icon: '❓', cls: 'skipped', reason: 'Unknown status.' };
    const savings = item.kg_co2_savings !== null && item.kg_co2_savings !== undefined
      ? formatNum(item.kg_co2_savings) + ' kg CO₂e/day'
      : 'N/A';
    const score = item.impact_score !== null && item.impact_score !== undefined
      ? formatNum(item.impact_score)
      : '—';

    html +=
      '<div class="trace-item">' +
        '<div class="trace-status-icon ' + cfg.cls + '" aria-hidden="true">' + cfg.icon + '</div>' +
        '<div class="trace-details">' +
          '<h4>' + escapeHtml(item.category) + '</h4>' +
          '<div class="trace-meta">' +
            'Potential savings: <strong>' + savings + '</strong> · ' +
            'Friction: ' + item.friction_weight + '/5 · ' +
            'Score: ' + score +
          '</div>' +
          '<div class="trace-reason">' + cfg.reason + '</div>' +
        '</div>' +
      '</div>';
  });

  body.innerHTML = html;
}


/* ====================================================================
   FEATURE 2: WHAT-IF SIMULATOR
   Sliders call POST /simulate with debounced 150ms delay.
   Results update an aria-live="polite" region.
   ==================================================================== */

const DIET_LEVELS = ['', 'pescatarian', 'vegetarian', 'vegan'];
const DIET_LABELS = ['No change', 'Pescatarian', 'Vegetarian', 'Vegan'];

/**
 * Build a simulated log payload by modifying the original breakdown.
 * Since we don't store the raw entry client-side, we reconstruct
 * a plausible scenario from the breakdown values + slider offsets.
 */
function buildSimPayload() {
  if (!dashboardBreakdown) return null;

  const carToBus = parseInt(document.getElementById('sim-car-to-bus').value, 10);
  const bikeToC = parseInt(document.getElementById('sim-bike-to-cycle').value, 10);
  const elecPct = parseInt(document.getElementById('sim-elec-reduce').value, 10);
  const dietIdx = parseInt(document.getElementById('sim-diet-shift').value, 10);

  // Build transport legs from the simulated swaps
  const transport = [];

  // We estimate original car & two-wheeler km from breakdown using factors
  // Car factor = 0.170 kg/km, two_wheeler ≈ 0.0513 kg/km (default 45 km/l)
  const carFactor = 0.170;
  const twFactor = 0.0513;
  const busFactor = 0.093;
  const origTransport = dashboardBreakdown.transport || 0;

  // Rough estimate of original km (for simulation purposes)
  // We'll just create hypothetical legs based on slider values
  if (carToBus > 0) {
    // Remaining car km approximated, shifted portion becomes bus
    transport.push({ mode: 'bus', distance_km: carToBus });
  }
  if (bikeToC > 0) {
    transport.push({ mode: 'cycling', distance_km: bikeToC });
  }

  // Keep some original transport that wasn't swapped
  // Approximate remaining original transport contribution as generic car/two_wheeler
  const swappedCarEmissions = carToBus * carFactor;
  const swappedTWEmissions = bikeToC * twFactor;
  const remainingTransportEmission = Math.max(0, origTransport - swappedCarEmissions - swappedTWEmissions);

  // Express remaining as car-equivalent km for the simulator
  if (remainingTransportEmission > 0.001) {
    const remainingKm = remainingTransportEmission / carFactor;
    transport.push({ mode: 'car', distance_km: parseFloat(remainingKm.toFixed(1)) });
  }

  const payload = { transport: transport };

  // Electricity
  const origElec = dashboardBreakdown.electricity || 0;
  const gridFactor = 0.71;
  if (origElec > 0) {
    const origKwh = origElec / gridFactor;
    const reducedKwh = origKwh * (1 - elecPct / 100);
    payload.electricity_kwh = parseFloat(reducedKwh.toFixed(2));
  }

  // Diet
  if (dietIdx > 0 && dietIdx < DIET_LEVELS.length) {
    payload.diet = DIET_LEVELS[dietIdx];
  }
  // If dietIdx === 0, keep original diet — but we don't know it, so omit and let server use default

  return payload;
}

/**
 * Call POST /simulate and update the aria-live region.
 */
async function runSimulation() {
  const payload = buildSimPayload();
  if (!payload) return;

  const result = await postJSON('/simulate', payload);

  const totalEl = document.getElementById('sim-total-value');
  const diffEl = document.getElementById('sim-diff-value');

  if (result.ok && result.data.simulated_breakdown) {
    const simTotal = result.data.simulated_breakdown.total;
    const origTotal = dashboardBreakdown.total;
    const diff = simTotal - origTotal;

    totalEl.textContent = formatNum(simTotal) + ' kg CO₂e';

    if (Math.abs(diff) < 0.005) {
      diffEl.textContent = 'No change from today';
      diffEl.className = 'sim-diff';
    } else if (diff < 0) {
      diffEl.textContent = '↓ ' + formatNum(Math.abs(diff)) + ' kg saved';
      diffEl.className = 'sim-diff savings';
    } else {
      diffEl.textContent = '↑ ' + formatNum(diff) + ' kg increase';
      diffEl.className = 'sim-diff increase';
    }
  } else {
    totalEl.textContent = 'Error';
    diffEl.textContent = result.data.error || 'Simulation failed';
    diffEl.className = 'sim-diff';
  }
}

// Debounced simulation — wraps runSimulation with 150ms debounce
// using setTimeout internally as required.
const debouncedSimulate = debounce(runSimulation, 150);

/**
 * Update the slider value labels and trigger a debounced simulation.
 */
function onSliderChange() {
  // Update value displays
  const carToBus = document.getElementById('sim-car-to-bus');
  const bikeToC = document.getElementById('sim-bike-to-cycle');
  const elecRed = document.getElementById('sim-elec-reduce');
  const dietShift = document.getElementById('sim-diet-shift');

  if (carToBus) {
    document.getElementById('sim-car-to-bus-val').textContent = carToBus.value + ' km';
  }
  if (bikeToC) {
    document.getElementById('sim-bike-to-cycle-val').textContent = bikeToC.value + ' km';
  }
  if (elecRed) {
    document.getElementById('sim-elec-reduce-val').textContent = elecRed.value + '%';
  }
  if (dietShift) {
    const idx = parseInt(dietShift.value, 10);
    document.getElementById('sim-diet-shift-val').textContent = DIET_LABELS[idx] || 'No change';
  }

  // Fire debounced API call
  debouncedSimulate();
}

// Attach slider listeners on dashboard page
function initSimulatorSliders() {
  const sliderIds = ['sim-car-to-bus', 'sim-bike-to-cycle', 'sim-elec-reduce', 'sim-diet-shift'];
  sliderIds.forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('input', onSliderChange);
    }
  });
}


/* ====================================================================
   PAGE INIT — detect which page we're on and bootstrap
   ==================================================================== */

document.addEventListener('DOMContentLoaded', () => {
  // Dashboard page
  if (document.getElementById('dashboard-loading')) {
    loadDashboard();
    initSimulatorSliders();
  }

  // Index page — check if user already onboarded
  if (document.getElementById('onboarding-section')) {
    checkExistingProfile();
  }

  // Radio option highlight on all pages
  document.querySelectorAll('.radio-option input[type="radio"]').forEach(radio => {
    radio.addEventListener('change', () => {
      const group = radio.closest('.radio-group');
      if (group) {
        group.querySelectorAll('.radio-option').forEach(opt => {
          opt.classList.toggle('selected', opt.querySelector('input').checked);
        });
      }
    });
  });
});

/**
 * If user already has a profile, skip onboarding and show log form directly.
 */
async function checkExistingProfile() {
  // Quick check: try loading dashboard to see if profile exists
  const result = await getJSON('/dashboard');
  if (result.ok && result.data.breakdown !== null) {
    // Has both profile and today's log — suggest going to dashboard
    document.getElementById('onboarding-section').classList.add('hidden');
    document.getElementById('log-section').classList.remove('hidden');
    showAlert('Welcome back! You already have a log for today. Submit a new one or check your dashboard.', 'info');
  } else if (result.ok && result.data.coach_message && !result.data.coach_message.includes('onboarding')) {
    // Has profile but no today's log — skip to log form
    document.getElementById('onboarding-section').classList.add('hidden');
    document.getElementById('log-section').classList.remove('hidden');
  }
  // Otherwise: show onboarding (default)
}
