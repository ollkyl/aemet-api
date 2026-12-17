import Chart from "chart.js/auto";
import zoomPlugin from "chartjs-plugin-zoom";
import "./style.css";

Chart.register(zoomPlugin);

type Field = "temperature" | "pressure" | "wind_speed";

interface Point extends Partial<Record<Field, number | null>> {
  datetime: string;
}

interface StationResult {
  station_id: string;
  station: string;
  data: Point[];
}

interface StationStatus {
  station_id: string;
  station: string;
  loaded_from: string | null;
  loaded_until: string | null;
  loading: boolean;
}

// FastAPI returns a string for our own errors and a list for validation errors
type ErrorDetail = string | { loc: (string | number)[]; msg: string }[];

const FIELDS: Field[] = ["temperature", "pressure", "wind_speed"];
const FIELD_LABELS: Record<Field, string> = {
  temperature: "Temperature, °C",
  pressure: "Pressure, hPa",
  wind_speed: "Wind speed, m/s",
};
const STATION_NAMES: Record<string, string> = {
  "89064": "Juan Carlos I",
  "89070": "Gabriel de Castilla",
};
const STATUS_POLL_MS = 5000;

const form = document.querySelector<HTMLFormElement>("#query")!;
const submitButton = form.querySelector<HTMLButtonElement>("button[type=submit]")!;
const spinner = document.querySelector<HTMLParagraphElement>("#spinner")!;
const errorBox = document.querySelector<HTMLParagraphElement>("#error")!;
const chartsBox = document.querySelector<HTMLDivElement>("#charts")!;
const toolbar = document.querySelector<HTMLDivElement>("#toolbar")!;
const downloadButton = document.querySelector<HTMLButtonElement>("#download")!;
const table = document.querySelector<HTMLTableElement>("#values")!;
const banner = document.querySelector<HTMLDivElement>("#banner")!;
const bannerText = document.querySelector<HTMLParagraphElement>("#banner-text")!;
const progressBox = document.querySelector<HTMLDivElement>("#progress")!;
const bannerClose = document.querySelector<HTMLButtonElement>("#banner-close")!;

let charts: Chart[] = [];
let shown: { results: StationResult[]; fields: Field[] } | null = null;
let wasLoading = false;

fillTimeOptions();
downloadButton.addEventListener("click", downloadCsv);
bannerClose.addEventListener("click", () => {
  banner.hidden = true;
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  void loadWeather();
});

void checkStatus();

async function loadWeather(): Promise<void> {
  const data = new FormData(form);
  const fields = data.getAll("fields") as Field[];
  const params = new URLSearchParams({
    // without an offset the API reads the time as Madrid local time
    start: `${data.get("start-date")}T${data.get("start-hour")}:${data.get("start-minute")}`,
    end: `${data.get("end-date")}T${data.get("end-hour")}:${data.get("end-minute")}`,
    aggregation: String(data.get("aggregation")),
  });
  for (const station of data.getAll("station")) {
    params.append("station", String(station));
  }
  for (const field of fields) {
    params.append("fields", field);
  }

  showError("");
  setLoading(true);
  let response: Response;
  let body;
  try {
    response = await fetch(`/api/v1/weather?${params}`);
    body = await response.json();
  } catch {
    showError("The API is not reachable");
    return;
  } finally {
    setLoading(false);
  }
  if (!response.ok) {
    showError(errorMessage(body.detail));
    return;
  }
  render(body.results, fields.length > 0 ? fields : FIELDS);
}

// AEMET records a measurement every 10 minutes, so finer minutes add nothing
function fillTimeOptions(): void {
  for (const select of form.querySelectorAll<HTMLSelectElement>(".hours")) {
    for (let hour = 0; hour < 24; hour++) {
      const value = String(hour).padStart(2, "0");
      select.add(new Option(value, value));
    }
  }
  for (const select of form.querySelectorAll<HTMLSelectElement>(".minutes")) {
    for (let minute = 0; minute < 60; minute += 10) {
      const value = String(minute).padStart(2, "0");
      select.add(new Option(value, value));
    }
  }
}

function errorMessage(detail: ErrorDetail): string {
  if (typeof detail === "string") {
    return detail;
  }
  const messages = [];
  for (const error of detail) {
    messages.push(`${error.loc.at(-1)}: ${error.msg}`);
  }
  return messages.join("; ");
}

// long periods take a few seconds to aggregate, so show that the request is running
function setLoading(loading: boolean): void {
  spinner.hidden = !loading;
  submitButton.disabled = loading;
}

function showError(message: string): void {
  errorBox.textContent = message;
  errorBox.hidden = message === "";
}

function render(results: StationResult[], fields: Field[]): void {
  for (const chart of charts) {
    chart.destroy();
  }
  charts = [];
  chartsBox.replaceChildren();

  // stations may have gaps at different times, so the axis holds every timestamp
  const timestamps = new Set<string>();
  for (const result of results) {
    for (const point of result.data) {
      timestamps.add(point.datetime);
    }
  }
  const labels = [...timestamps].sort((a, b) => Date.parse(a) - Date.parse(b));

  for (const field of fields) {
    const datasets = [];
    for (const result of results) {
      const values = new Map<string, number | null>();
      for (const point of result.data) {
        values.set(point.datetime, point[field] ?? null);
      }
      const data = [];
      for (const label of labels) {
        data.push(values.get(label) ?? null);
      }
      datasets.push({ label: `${result.station_id} ${result.station}`, data });
    }
    const canvas = document.createElement("canvas");
    chartsBox.append(canvas);
    const chart = new Chart(canvas, {
      type: "line",
      data: { labels: labels.map(shortDatetime), datasets },
      options: {
        plugins: {
          title: { display: true, text: FIELD_LABELS[field] },
          zoom: {
            zoom: { wheel: { enabled: true }, pinch: { enabled: true }, mode: "x" },
            pan: { enabled: true, mode: "x" },
          },
        },
      },
    });
    canvas.addEventListener("dblclick", () => chart.resetZoom());
    charts.push(chart);
  }
  shown = { results, fields };
  toolbar.hidden = false;

  renderTable(results, fields);
}

// "2025-10-26T02:00:00+01:00" -> "2025-10-26 02:00 +01:00", the offset tells DST hours apart
function shortDatetime(value: string): string {
  return value.replace(/^(.{10})T(.{5}):00/, "$1 $2 ");
}

function renderTable(results: StationResult[], fields: Field[]): void {
  table.replaceChildren();
  const header = table.createTHead().insertRow();
  for (const title of ["Station", "Datetime", ...fields.map((f) => FIELD_LABELS[f])]) {
    header.insertCell().textContent = title;
  }

  const body = table.createTBody();
  for (const result of results) {
    for (const point of result.data) {
      const row = body.insertRow();
      row.insertCell().textContent = result.station_id;
      row.insertCell().textContent = point.datetime;
      for (const field of fields) {
        row.insertCell().textContent = String(point[field] ?? "—");
      }
    }
  }
  if (body.rows.length === 0) {
    body.insertRow().insertCell().textContent = "No data for this period";
  }
}

async function checkStatus(): Promise<void> {
  let statuses: StationStatus[];
  try {
    const response = await fetch("/api/v1/status");
    statuses = await response.json();
  } catch {
    setTimeout(checkStatus, STATUS_POLL_MS);
    return;
  }

  if (statuses.some((s) => s.loading)) {
    wasLoading = true;
    showBanner("Downloading history from AEMET up to today", false);
    renderProgress(statuses);
    setTimeout(checkStatus, STATUS_POLL_MS);
  } else if (wasLoading) {
    showBanner("Data loaded", true);
    progressBox.replaceChildren();
  }
}

function renderProgress(statuses: StationStatus[]): void {
  progressBox.replaceChildren();
  for (const status of statuses) {
    let percent = 0;
    let note = "waiting";
    if (status.loaded_from && status.loaded_until) {
      // the worker downloads from the oldest date towards today
      const from = Date.parse(status.loaded_from);
      percent = ((Date.parse(status.loaded_until) - from) / (Date.now() - from)) * 100;
      note = `${monthYear(status.loaded_from)} – ${monthYear(status.loaded_until)}`;
    }
    if (!status.loading) {
      percent = 100;
      note += ", done";
    }

    const row = document.createElement("div");
    row.className = "progress-row";
    const label = document.createElement("span");
    label.textContent = `${status.station_id} (${STATION_NAMES[status.station_id] ?? status.station})`;
    const bar = document.createElement("progress");
    bar.max = 100;
    bar.value = percent;
    const text = document.createElement("span");
    text.textContent = note;
    row.append(label, bar, text);
    progressBox.append(row);
  }
}

function showBanner(text: string, done: boolean): void {
  bannerText.textContent = text;
  banner.classList.toggle("done", done);
  bannerClose.hidden = !done;
  banner.hidden = false;
}

function monthYear(value: string): string {
  const options = { month: "long", year: "numeric", timeZone: "Europe/Madrid" } as const;
  return new Date(value).toLocaleDateString("en-GB", options);
}

function downloadCsv(): void {
  if (!shown) {
    return;
  }
  const lines = [["station_id", "station", "datetime", ...shown.fields].join(",")];
  for (const result of shown.results) {
    for (const point of result.data) {
      const row = [result.station_id, `"${result.station}"`, point.datetime];
      for (const field of shown.fields) {
        row.push(String(point[field] ?? ""));
      }
      lines.push(row.join(","));
    }
  }

  const blob = new Blob([lines.join("\n")], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "weather.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}
