import React, { useEffect } from "react";
import { columns } from "./common.js";
export default function Grid({ rows }) {
  useEffect(() => { requestAnimationFrame(() => requestAnimationFrame(() => { window.gridReady = performance.now(); })); }, []);
  return <div className="viewport" data-scroll><table><thead><tr>{columns.map(c => <th key={c.key}>{c.name}</th>)}</tr></thead><tbody>{rows.map(row => <tr key={row.id}>{columns.map(c => <td key={c.key}>{row[c.key]}</td>)}</tr>)}</tbody></table></div>;
}
