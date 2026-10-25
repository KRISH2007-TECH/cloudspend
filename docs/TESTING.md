# Testing

Run `python -m pytest -q` from the project root. Tests create temporary SQLite databases and cover schema initialization, foreign-key enforcement, transaction and duplicate behavior, CSV normalization and errors, currency isolation, baseline and Isolation Forest behavior, chronological forecasting, savings arithmetic, budget thresholds, recommendation feedback, and reset confirmation.

The deterministic synthetic fixture tests known spikes. The separate demo scenario labels exist only for evaluation and are not passed to the detector.

Manual smoke test:

1. `python scripts\generate_demo_data.py --days 120 --seed 42`
2. `streamlit run app.py`
3. Open the local app, check Overview and Cost explorer, run both anomaly methods and forecasting, save a forecast, and verify history.
4. Import a small mapped CSV and check that a second import of the same file is blocked.
5. Save a recommendation status and a hypothetical savings scenario.
6. Confirm demo reset and verify imported records remain.
