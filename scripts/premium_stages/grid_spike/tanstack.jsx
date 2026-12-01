import React, { useEffect, useState } from "react";
import { useTable } from "@tanstack/react-table";
import { columns } from "./common.js";
const definitions = columns.map(c => ({ accessorKey: c.key, header: c.name }));
export default function Grid({ rows }) {
  const [top, setTop] = useState(0);
  const table = useTable({ features: {}, data: rows, columns: definitions, getRowId: row => row.id });
  const model = table.getRowModel().rows;
  const start = Math.max(0, Math.floor(top / 32) - 4);
  useEffect(() => { requestAnimationFrame(() => requestAnimationFrame(() => { window.gridReady = performance.now(); })); }, []);
  return <div className="viewport" data-scroll onScroll={event => setTop(event.currentTarget.scrollTop)}><table><thead><tr>{columns.map(c => <th key={c.key}>{c.name}</th>)}</tr></thead><tbody>
    <tr aria-hidden="true" style={{ height: start * 32 }} /><>{model.slice(start, start + 32).map(row => <tr key={row.id}>{row.getAllCells().map(cell => <td key={cell.id}>{String(cell.getValue())}</td>)}</tr>)}</>
    <tr aria-hidden="true" style={{ height: Math.max(0, model.length - start - 32) * 32 }} />
  </tbody></table></div>;
}
