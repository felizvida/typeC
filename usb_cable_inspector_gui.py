#!/usr/bin/env python3
"""
Local browser GUI for the macOS-first typeC USB-C inspector.

The web UI uses only Python's standard library. It serves a local dashboard and
reuses usb_cable_inspector.py for all USB-C, USB-PD, Thunderbolt/USB4, and power
inspection.
"""

from __future__ import annotations

import argparse
import errno
import json
import platform
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import usb_cable_inspector as inspector


PACKAGED_IDLE_TIMEOUT_SECONDS = 30 * 60


HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>typeC USB-C Inspector</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f4f6f8;
      --panel: #ffffff;
      --ink: #16202a;
      --muted: #657282;
      --border: #d8dee7;
      --soft-border: #edf0f4;
      --accent: #235fd6;
      --accent-soft: #edf3ff;
      --good: #13734d;
      --good-soft: #e3f5ed;
      --warn: #9a6700;
      --warn-soft: #fff5d6;
      --bad: #b42318;
      --bad-soft: #fdeceb;
      --shadow: 0 1px 2px rgba(22, 32, 42, 0.08), 0 10px 28px rgba(22, 32, 42, 0.04);
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      min-height: 100vh;
      overflow-x: hidden;
      background: var(--bg);
      color: var(--ink);
      font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      letter-spacing: 0;
    }

    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 14px 18px;
      background: var(--panel);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 3;
    }

    .brand {
      display: grid;
      gap: 2px;
    }

    h1 {
      margin: 0;
      font-size: 18px;
      font-weight: 700;
      letter-spacing: 0;
    }

    .subtitle {
      color: var(--muted);
      font-size: 12px;
    }

    button, input {
      font: inherit;
      letter-spacing: 0;
    }

    button {
      border: 1px solid var(--border);
      border-radius: 6px;
      background: #fff;
      color: var(--ink);
      padding: 7px 10px;
      cursor: pointer;
    }

    button.primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }

    button:disabled {
      color: var(--muted);
      cursor: wait;
    }

    label {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      color: var(--muted);
      white-space: nowrap;
    }

    input[type="number"] {
      width: 58px;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 7px;
      background: #fff;
      color: var(--ink);
    }

    .toolbar {
      display: flex;
      align-items: center;
      justify-content: flex-end;
      flex-wrap: wrap;
      gap: 8px;
    }

    main {
      display: grid;
      grid-template-columns: minmax(280px, 0.85fr) minmax(420px, 1.4fr);
      grid-template-rows: auto 1fr;
      gap: 14px;
      padding: 14px;
    }

    section {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 8px;
      box-shadow: var(--shadow);
      min-width: 0;
    }

    .assessment {
      grid-column: 1 / -1;
      padding: 16px;
    }

    .assessment-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 12px;
    }

    .assessment-copy {
      display: grid;
      gap: 8px;
      min-width: 0;
    }

    h2 {
      margin: 0;
      font-size: 22px;
      font-weight: 750;
      letter-spacing: 0;
      overflow-wrap: anywhere;
    }

    .timestamp {
      color: var(--muted);
      font-size: 12px;
      text-align: right;
      overflow-wrap: anywhere;
    }

    .badge {
      display: inline-flex;
      align-items: center;
      border-radius: 999px;
      padding: 3px 9px;
      font-size: 12px;
      font-weight: 700;
      text-transform: uppercase;
      background: #e8edf7;
      color: #24324a;
      margin-bottom: 10px;
    }

    .badge.strong { background: #dff3e9; color: var(--good); }
    .badge.medium { background: #e7efff; color: var(--accent); }
    .badge.low { background: #fff2cc; color: var(--warn); }
    .badge.none { background: #fde8e6; color: var(--bad); }

    .metrics {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 10px;
      margin: 8px 0 14px;
    }

    .metric {
      display: grid;
      gap: 3px;
      padding: 12px;
      border: 1px solid var(--soft-border);
      border-radius: 8px;
      background: #fbfcfe;
      min-height: 84px;
    }

    .metric-label {
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
      text-transform: uppercase;
    }

    .metric-value {
      font-size: 18px;
      font-weight: 750;
      overflow-wrap: anywhere;
    }

    .metric-detail {
      color: var(--muted);
      font-size: 12px;
      overflow-wrap: anywhere;
    }

    .metric.good { border-color: #b9e4d0; background: var(--good-soft); }
    .metric.warn { border-color: #eed589; background: var(--warn-soft); }
    .metric.bad { border-color: #f4b7b2; background: var(--bad-soft); }
    .metric.info { border-color: #c8d8fb; background: var(--accent-soft); }

    .insight-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 14px;
    }

    .summary-block h3,
    .ports h3,
    .detail h3 {
      margin: 0 0 8px;
      font-size: 13px;
      color: var(--muted);
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0;
    }

    .summary-block {
      border-top: 1px solid var(--soft-border);
      padding-top: 12px;
      min-width: 0;
    }

    ul {
      margin: 0;
      padding-left: 18px;
    }

    li + li { margin-top: 5px; }

    .empty {
      color: var(--muted);
      margin: 0;
    }

    .ports {
      padding: 12px;
      min-height: 440px;
    }

    .port-list {
      display: grid;
      gap: 8px;
    }

    .port-row {
      width: 100%;
      text-align: left;
      border: 1px solid var(--border);
      background: #fff;
      border-radius: 8px;
      padding: 12px;
      display: grid;
      gap: 8px;
    }

    .port-row.active {
      border-color: var(--accent);
      box-shadow: 0 0 0 2px rgba(35, 95, 214, 0.12);
    }

    .port-title {
      font-weight: 700;
      overflow-wrap: anywhere;
    }

    .port-meta {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      color: var(--muted);
      font-size: 13px;
    }

    .port-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }

    .chip {
      display: inline-flex;
      align-items: center;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: #f8fafc;
      color: var(--ink);
      padding: 3px 8px;
      font-size: 12px;
      font-weight: 700;
      white-space: nowrap;
    }

    .chip.good { border-color: #b9e4d0; background: var(--good-soft); color: var(--good); }
    .chip.warn { border-color: #eed589; background: var(--warn-soft); color: var(--warn); }
    .chip.bad { border-color: #f4b7b2; background: var(--bad-soft); color: var(--bad); }
    .chip.info { border-color: #c8d8fb; background: var(--accent-soft); color: var(--accent); }

    .state {
      font-weight: 700;
      color: var(--muted);
    }

    .state.connected,
    .state.usb-device { color: var(--good); }

    .detail {
      padding: 12px;
      min-height: 440px;
      display: grid;
      grid-template-rows: auto 1fr;
    }

    pre {
      margin: 0;
      padding: 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: #fbfcfe;
      overflow: auto;
      white-space: pre-wrap;
      word-break: break-word;
      font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      letter-spacing: 0;
    }

    footer {
      padding: 0 14px 14px;
      color: var(--muted);
      font-size: 12px;
    }

    .status {
      overflow-wrap: anywhere;
    }

    @media (max-width: 860px) {
      header {
        align-items: flex-start;
        flex-direction: column;
      }

      .toolbar {
        justify-content: flex-start;
      }

      main {
        grid-template-columns: 1fr;
      }

      .metrics {
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }

      .insight-grid {
        grid-template-columns: 1fr;
      }
    }

    @media (max-width: 520px) {
      .toolbar {
        width: 100%;
        display: grid;
        grid-template-columns: 1fr;
      }

      .toolbar button,
      .toolbar label {
        width: 100%;
        min-width: 0;
      }

      .toolbar button {
        text-align: center;
      }

      .assessment-head {
        flex-direction: column;
      }

      .timestamp {
        text-align: left;
      }

      .metrics {
        grid-template-columns: 1fr;
      }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <h1>typeC USB-C Inspector</h1>
      <div class="subtitle">Observed capability and cable identity</div>
    </div>
    <div class="toolbar">
      <button class="primary" id="refresh">Refresh</button>
      <label><input type="checkbox" id="auto"> Auto</label>
      <label>Every <input type="number" id="interval" min="1" max="30" value="2"> s</label>
      <label><input type="checkbox" id="raw"> Raw</label>
      <button id="export">Export JSON</button>
      <button id="quit">Quit typeC</button>
    </div>
  </header>

  <main>
    <section class="assessment">
      <div class="assessment-head">
        <div class="assessment-copy">
          <h2 id="headline">Loading...</h2>
          <div id="confidence" class="badge">unknown</div>
        </div>
        <div id="timestamp" class="timestamp"></div>
      </div>
      <div id="metrics" class="metrics"></div>
      <div class="insight-grid">
        <div class="summary-block">
          <h3>Evidence</h3>
          <ul id="signals"></ul>
        </div>
        <div class="summary-block">
          <h3>Limitations</h3>
          <ul id="limitations"></ul>
        </div>
        <div class="summary-block">
          <h3>Recommendation</h3>
          <p id="recommendation" class="empty"></p>
        </div>
      </div>
    </section>

    <section class="ports">
      <h3>Ports</h3>
      <div id="ports" class="port-list"></div>
    </section>

    <section class="detail">
      <h3>Port Detail</h3>
      <pre id="detail">Select a port.</pre>
    </section>
  </main>

  <footer>
    <span id="status" class="status">Ready</span>
  </footer>

  <script>
    const state = {
      payload: null,
      selectedPort: 0,
      timer: null,
      refreshing: false
    };

    const el = {
      refresh: document.getElementById("refresh"),
      auto: document.getElementById("auto"),
      interval: document.getElementById("interval"),
      raw: document.getElementById("raw"),
      exportButton: document.getElementById("export"),
      quitButton: document.getElementById("quit"),
      headline: document.getElementById("headline"),
      confidence: document.getElementById("confidence"),
      timestamp: document.getElementById("timestamp"),
      metrics: document.getElementById("metrics"),
      signals: document.getElementById("signals"),
      limitations: document.getElementById("limitations"),
      recommendation: document.getElementById("recommendation"),
      ports: document.getElementById("ports"),
      detail: document.getElementById("detail"),
      status: document.getElementById("status")
    };

    function setStatus(text) {
      el.status.textContent = text;
    }

    function disableControls() {
      for (const control of [el.refresh, el.auto, el.interval, el.raw, el.exportButton, el.quitButton]) {
        control.disabled = true;
      }
      if (state.timer) {
        clearInterval(state.timer);
        state.timer = null;
      }
    }

    function renderList(target, items) {
      target.textContent = "";
      if (!items || items.length === 0) {
        const empty = document.createElement("p");
        empty.className = "empty";
        empty.textContent = "None";
        target.replaceWith(empty);
        empty.id = target.id;
        el[target.id] = empty;
        return;
      }
      if (target.tagName !== "UL") {
        const list = document.createElement("ul");
        list.id = target.id;
        target.replaceWith(list);
        target = list;
        el[target.id] = list;
      }
      for (const item of items) {
        const li = document.createElement("li");
        li.textContent = item;
        target.appendChild(li);
      }
    }

    function renderMetrics(items) {
      el.metrics.textContent = "";
      for (const item of items || []) {
        const card = document.createElement("div");
        card.className = `metric ${item.tone || ""}`.trim();

        const label = document.createElement("div");
        label.className = "metric-label";
        label.textContent = item.label;

        const value = document.createElement("div");
        value.className = "metric-value";
        value.textContent = item.value;

        const detail = document.createElement("div");
        detail.className = "metric-detail";
        detail.textContent = item.detail || "";

        card.append(label, value, detail);
        el.metrics.appendChild(card);
      }
    }

    function render(payload) {
      state.payload = payload;
      const view = payload.view;
      el.headline.textContent = view.headline;
      el.confidence.textContent = view.confidence;
      el.confidence.className = `badge ${view.confidence}`;
      el.timestamp.textContent = view.timestamp;
      renderMetrics(view.metrics);
      renderList(el.signals, view.signals);
      renderList(el.limitations, view.limitations);
      el.recommendation.textContent = view.recommendation || "None";

      el.ports.textContent = "";
      view.ports.forEach((port, index) => {
        const button = document.createElement("button");
        button.className = "port-row" + (index === state.selectedPort ? " active" : "");
        button.type = "button";
        button.addEventListener("click", () => selectPort(index));

        const title = document.createElement("div");
        title.className = "port-title";
        title.textContent = port.label;

        const meta = document.createElement("div");
        meta.className = "port-meta";
        const status = document.createElement("span");
        status.className = `state ${port.state.toLowerCase().replaceAll(" ", "-")}`;
        status.textContent = port.state;
        const evidence = document.createElement("span");
        evidence.textContent = port.evidence;
        meta.append(status, evidence);

        const chips = document.createElement("div");
        chips.className = "port-chips";
        for (const chip of port.chips || []) {
          const item = document.createElement("span");
          item.className = `chip ${chip.tone || ""}`.trim();
          item.textContent = chip.label;
          chips.appendChild(item);
        }

        button.append(title, chips, meta);
        el.ports.appendChild(button);
      });

      if (view.ports.length === 0) {
        const empty = document.createElement("p");
        empty.className = "empty";
        empty.textContent = "No USB-C ports reported.";
        el.ports.appendChild(empty);
        el.detail.textContent = "No port detail is available.";
      } else {
        if (state.selectedPort >= view.ports.length) state.selectedPort = 0;
        selectPort(state.selectedPort, false);
      }
    }

    function selectPort(index, rerender = true) {
      state.selectedPort = index;
      if (!state.payload) return;
      const port = state.payload.view.ports[index];
      el.detail.textContent = port ? port.detail : "No port detail is available.";
      if (rerender) render(state.payload);
    }

    async function refresh() {
      if (state.refreshing) return;
      state.refreshing = true;
      el.refresh.disabled = true;
      setStatus("Refreshing...");
      const started = performance.now();
      try {
        const raw = el.raw.checked ? "1" : "0";
        const response = await fetch(`/api/snapshot?raw=${raw}`, { cache: "no-store" });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "Refresh failed");
        render(payload);
        const elapsed = ((performance.now() - started) / 1000).toFixed(1);
        setStatus(`Updated in ${elapsed}s`);
      } catch (error) {
        setStatus(error.message);
        el.detail.textContent = error.stack || String(error);
      } finally {
        state.refreshing = false;
        el.refresh.disabled = false;
      }
    }

    function configureAutoRefresh() {
      if (state.timer) {
        clearInterval(state.timer);
        state.timer = null;
      }
      if (!el.auto.checked) return;
      const seconds = Math.max(1, Number.parseInt(el.interval.value || "2", 10));
      state.timer = setInterval(refresh, seconds * 1000);
    }

    function exportJson() {
      if (!state.payload) return;
      const blob = new Blob([JSON.stringify(state.payload.snapshot, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const stamp = (state.payload.view.timestamp || "snapshot").replaceAll(":", "-");
      a.href = url;
      a.download = `typeC-${stamp}.json`;
      a.click();
      URL.revokeObjectURL(url);
    }

    async function quitTypeC() {
      setStatus("Quitting typeC...");
      disableControls();
      try {
        await fetch("/api/shutdown", { method: "POST", cache: "no-store" });
      } catch (_error) {
        // The server may close before the browser receives the response.
      }
      setStatus("typeC stopped. You can close this tab.");
    }

    el.refresh.addEventListener("click", refresh);
    el.auto.addEventListener("change", configureAutoRefresh);
    el.interval.addEventListener("change", configureAutoRefresh);
    el.raw.addEventListener("change", refresh);
    el.exportButton.addEventListener("click", exportJson);
    el.quitButton.addEventListener("click", quitTypeC);

    refresh();
  </script>
</body>
</html>
"""


def build_view_model(snapshot: dict[str, Any]) -> dict[str, Any]:
    summary = snapshot.get("capacity_summary") or {}
    ports = sorted(
        snapshot.get("ports", []) or [],
        key=lambda port: port.get("port_number") if isinstance(port.get("port_number"), int) else 999,
    )
    return {
        "timestamp": str(snapshot.get("timestamp", "unknown time")),
        "headline": capacity_headline(summary),
        "confidence": str(summary.get("confidence", "unknown")),
        "metrics": build_summary_metrics(summary),
        "signals": [str(item) for item in summary.get("signals", [])],
        "limitations": [str(item) for item in summary.get("limitations", [])],
        "recommendation": summary.get("recommendation"),
        "ports": [build_port_view_model(port) for port in ports],
        "warnings": [str(item) for item in snapshot.get("warnings", [])],
        "note": str(snapshot.get("note", "")),
    }


def capacity_headline(summary: dict[str, Any]) -> str:
    confidence = summary.get("confidence")
    if summary.get("has_cable_e_marker"):
        return "Cable identity is visible"
    if summary.get("connected_port_count", 0) > 0:
        return "Connection detected; cable identity hidden"
    if confidence == "medium":
        return "Observed capability is available"
    if confidence == "low":
        return "Connection detected with limited evidence"
    if confidence == "none":
        return "No active USB-C cable evidence"
    return "USB-C assessment"


def build_summary_metrics(summary: dict[str, Any]) -> list[dict[str, str]]:
    connected_count = summary.get("connected_port_count", 0)
    if not isinstance(connected_count, int):
        connected_count = 0

    fastest = summary.get("observed_fastest_usb_link")
    speed_value = "Not observed"
    speed_detail = "No active USB device speed"
    speed_tone = "warn"
    if isinstance(fastest, dict):
        link = fastest.get("usb_link") or {}
        device = fastest.get("device") or {}
        speed_value = str(link.get("rate") or link.get("name") or "Observed")
        speed_detail = str(device.get("name") or fastest.get("port_description") or "USB device")
        speed_tone = "info"

    has_marker = bool(summary.get("has_cable_e_marker"))
    if has_marker:
        identity_value = "Visible"
        identity_detail = "Cable e-marker exposed"
        identity_tone = "good"
    elif connected_count:
        identity_value = "Hidden"
        identity_detail = "Cable rating not proven"
        identity_tone = "warn"
    else:
        identity_value = "Not visible"
        identity_detail = "No active cable path"
        identity_tone = "bad"

    confidence = str(summary.get("confidence", "unknown"))
    confidence_detail = {
        "strong": "Cable identity evidence",
        "medium": "Observed negotiation",
        "low": "Limited OS evidence",
        "none": "Nothing active",
    }.get(confidence, "Current assessment")
    confidence_tone = {
        "strong": "good",
        "medium": "info",
        "low": "warn",
        "none": "bad",
    }.get(confidence, "info")

    return [
        {
            "label": "Connection",
            "value": f"{connected_count} active" if connected_count else "None active",
            "detail": "macOS-visible USB-C attach",
            "tone": "good" if connected_count else "bad",
        },
        {
            "label": "Observed speed",
            "value": speed_value,
            "detail": speed_detail,
            "tone": speed_tone,
        },
        {
            "label": "Cable identity",
            "value": identity_value,
            "detail": identity_detail,
            "tone": identity_tone,
        },
        {
            "label": "Confidence",
            "value": confidence,
            "detail": confidence_detail,
            "tone": confidence_tone,
        },
    ]


def build_port_view_model(port: dict[str, Any]) -> dict[str, Any]:
    title = port.get("description") or f"Port {port.get('port_number', '?')}"
    number = port.get("port_number")
    label = f"Port {number}: {title}" if number is not None else str(title)
    return {
        "label": label,
        "state": port_state(port),
        "evidence": port_evidence(port),
        "chips": build_port_chips(port),
        "detail": inspector.format_port(port),
    }


def port_state(port: dict[str, Any]) -> str:
    assessment = port.get("capacity_assessment") or {}
    if port.get("connected") or port.get("connection_active") or assessment.get("status") == "connected":
        return "Connected"
    if port.get("usb_devices"):
        return "USB device"
    return "No connection"


def port_evidence(port: dict[str, Any]) -> str:
    parts: list[str] = []
    assessment = port.get("capacity_assessment") or {}

    if assessment.get("has_cable_e_marker"):
        parts.append("e-marker")

    speed = assessment.get("observed_fastest_usb_link")
    if isinstance(speed, dict):
        name = speed.get("name")
        rate = speed.get("rate")
        if name and rate:
            parts.append(f"{name} {rate}")
        elif name:
            parts.append(str(name))

    power = assessment.get("observed_best_power_source_option")
    if isinstance(power, dict) and power.get("max_power_mw"):
        parts.append(f"{power['max_power_mw'] / 1000:g} W")

    transports = port.get("active_transports") or []
    if "DisplayPort" in transports:
        parts.append("DisplayPort")
    if port.get("usb_superspeed_active") and not speed:
        parts.append("SuperSpeed lanes")

    if port_state(port) == "Connected" and not assessment.get("has_cable_e_marker"):
        parts.append("cable identity hidden")

    if not parts:
        signals = assessment.get("signals") or []
        if signals:
            return str(signals[0])
        return "No evidence yet"
    return " | ".join(parts)


def build_port_chips(port: dict[str, Any]) -> list[dict[str, str]]:
    assessment = port.get("capacity_assessment") or {}
    state = port_state(port)
    chips = [
        {
            "label": state,
            "tone": "good" if state in {"Connected", "USB device"} else "bad",
        }
    ]

    speed = assessment.get("observed_fastest_usb_link")
    if isinstance(speed, dict):
        rate = speed.get("rate")
        name = speed.get("name")
        chips.append({"label": str(rate or name or "USB speed observed"), "tone": "info"})
    elif port.get("usb_superspeed_active"):
        chips.append({"label": "SuperSpeed lanes", "tone": "info"})

    if assessment.get("has_cable_e_marker"):
        chips.append({"label": "e-marker visible", "tone": "good"})
    elif state == "Connected":
        chips.append({"label": "identity hidden", "tone": "warn"})

    power = assessment.get("observed_best_power_source_option")
    if isinstance(power, dict) and power.get("max_power_mw"):
        chips.append({"label": f"{power['max_power_mw'] / 1000:g} W", "tone": "info"})

    transports = port.get("active_transports") or []
    if "DisplayPort" in transports:
        chips.append({"label": "DisplayPort", "tone": "info"})
    elif "USB2" in transports:
        chips.append({"label": "USB2 active", "tone": "info"})
    elif "USB3" in transports:
        chips.append({"label": "USB3 active", "tone": "info"})

    return chips


def format_overall_text(model: dict[str, Any]) -> str:
    lines = [
        model["headline"],
        f"Confidence: {model['confidence']}",
        "",
    ]
    if model.get("signals"):
        lines.append("Evidence")
        lines.extend(f"- {signal}" for signal in model["signals"])
        lines.append("")
    if model.get("limitations"):
        lines.append("Limitations")
        lines.extend(f"- {limitation}" for limitation in model["limitations"])
        lines.append("")
    if model.get("recommendation"):
        lines.append("Recommendation")
        lines.append(str(model["recommendation"]))
        lines.append("")
    if model.get("warnings"):
        lines.append("Warnings")
        lines.extend(f"- {warning}" for warning in model["warnings"])
        lines.append("")
    if model.get("note"):
        lines.append("Note")
        lines.append(model["note"])
    return "\n".join(lines).strip()


def parse_bool(values: list[str] | None) -> bool:
    if not values:
        return False
    return values[0].lower() in {"1", "true", "yes", "on"}


def make_payload(include_raw: bool = False) -> dict[str, Any]:
    snapshot = inspector.collect_snapshot(include_raw=include_raw)
    return {
        "snapshot": snapshot,
        "view": build_view_model(snapshot),
    }


class TypeCServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        idle_timeout_seconds: int = 0,
    ) -> None:
        super().__init__(server_address, request_handler_class)
        self.idle_timeout_seconds = idle_timeout_seconds
        self.shutdown_requested = False
        self._last_request_at = time.monotonic()
        self._activity_lock = threading.Lock()

    def touch(self) -> None:
        with self._activity_lock:
            self._last_request_at = time.monotonic()

    def idle_for(self) -> float:
        with self._activity_lock:
            return time.monotonic() - self._last_request_at

    def request_shutdown(self) -> None:
        self.shutdown_requested = True
        self.shutdown()


class TypeCRequestHandler(BaseHTTPRequestHandler):
    server_version = "typeC-gui/0.4"

    def do_GET(self) -> None:
        self.touch_server()
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            self.send_html(HTML)
        elif parsed.path == "/api/snapshot":
            self.send_snapshot(parsed.query)
        elif parsed.path == "/api/health":
            self.send_json({"ok": True})
        elif parsed.path == "/favicon.ico":
            self.send_empty()
        else:
            self.send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        self.touch_server()
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/shutdown":
            self.send_shutdown()
        else:
            self.send_json({"error": "Not found"}, status=404)

    def touch_server(self) -> None:
        if isinstance(self.server, TypeCServer):
            self.server.touch()

    def send_snapshot(self, query: str) -> None:
        params = urllib.parse.parse_qs(query)
        include_raw = parse_bool(params.get("raw"))
        try:
            payload = make_payload(include_raw=include_raw)
        except Exception as exc:  # pragma: no cover - defensive server boundary
            self.send_json(
                {
                    "error": "".join(traceback.format_exception_only(type(exc), exc)).strip(),
                    "traceback": traceback.format_exc(),
                },
                status=500,
            )
            return
        self.send_json(payload)

    def send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_empty(self) -> None:
        self.send_response(204)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def send_shutdown(self) -> None:
        self.send_json({"ok": True, "message": "typeC is shutting down."})
        if isinstance(self.server, TypeCServer):
            threading.Thread(target=self.server.request_shutdown, daemon=True).start()

    def log_message(self, _format: str, *_args: Any) -> None:
        return


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Open the local typeC USB-C inspector GUI.")
    parser.add_argument("--host", default="127.0.0.1", help="Host for the local GUI server.")
    parser.add_argument("--port", type=int, default=8765, help="Port for the local GUI server.")
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser automatically.")
    parser.add_argument(
        "--idle-timeout",
        type=int,
        default=None,
        help="Seconds without browser activity before the GUI server exits. Defaults to 30 minutes in packaged apps and disabled when run from source.",
    )
    return parser


def default_idle_timeout_seconds(frozen: bool | None = None) -> int:
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    return PACKAGED_IDLE_TIMEOUT_SECONDS if frozen else 0


def create_server(host: str, port: int, idle_timeout_seconds: int = 0) -> TypeCServer:
    try:
        return TypeCServer((host, port), TypeCRequestHandler, idle_timeout_seconds=idle_timeout_seconds)
    except OSError as exc:
        if port != 0 and exc.errno == errno.EADDRINUSE:
            return TypeCServer((host, 0), TypeCRequestHandler, idle_timeout_seconds=idle_timeout_seconds)
        raise


def start_idle_monitor(server: TypeCServer) -> None:
    if server.idle_timeout_seconds <= 0:
        return

    def monitor() -> None:
        interval = max(1, min(30, server.idle_timeout_seconds // 4))
        while not server.shutdown_requested:
            time.sleep(interval)
            if server.idle_for() >= server.idle_timeout_seconds:
                server.request_shutdown()
                return

    threading.Thread(target=monitor, daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if platform.system() != "Darwin":
        print("The GUI is macOS-focused. On Windows, use windows_usb_cable_inspector.py.", file=sys.stderr)
        return 2

    idle_timeout = args.idle_timeout if args.idle_timeout is not None else default_idle_timeout_seconds()
    server = create_server(args.host, args.port, idle_timeout_seconds=idle_timeout)
    start_idle_monitor(server)
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    print(f"typeC GUI running at {url}")
    if args.port != 0 and port != args.port:
        print(f"Port {args.port} was busy, so typeC picked {port} instead.")
    if idle_timeout > 0:
        if idle_timeout >= 60:
            print(f"typeC will exit after {idle_timeout // 60} minutes without browser activity.")
        else:
            print(f"typeC will exit after {idle_timeout} seconds without browser activity.")
    print("Press Ctrl-C to stop.")

    if not args.no_open:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
