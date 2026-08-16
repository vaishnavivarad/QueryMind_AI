def create_chart_data(columns, rows):
    """Return chart-ready JSON dict or None if not chartable."""
    try:
        if not rows or len(columns) < 2:
            return None

        # Find a numeric column
        numeric_col_idx = None
        for i in range(1, len(columns)):
            try:
                float(rows[0][i])
                numeric_col_idx = i
                break
            except (ValueError, TypeError):
                pass

        if numeric_col_idx is None:
            return None

        labels = [str(r[0]) for r in rows]
        values = []
        for r in rows:
            try:
                values.append(float(r[numeric_col_idx]))
            except:
                values.append(0)

        return {
            "labels": labels,
            "dataset_label": columns[numeric_col_idx],
            "values": values,
            "x_label": columns[0],
            "y_label": columns[numeric_col_idx]
        }
    except Exception:
        return None
