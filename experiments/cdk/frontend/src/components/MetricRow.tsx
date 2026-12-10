import type { Metric, Stats } from "../types";
import { spread, value } from "../data";
export function Stat({ stat, unit }: { stat: Stats; unit: string }) {
  return (
    <>
      <strong>{value(stat.mean, unit)}</strong>{" "}
      <small>{spread(stat, unit)}</small>
    </>
  );
}
export function MetricRow({ metric }: { metric: Metric }) {
  return (
    <tr>
      <th scope="row">{metric.name}</th>
      <td>
        <Stat stat={metric.learning} unit={metric.unit} />
      </td>
      <td>
        <Stat stat={metric.control} unit={metric.unit} />
      </td>
    </tr>
  );
}
