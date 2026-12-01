export const columns = Array.from({ length: 20 }, (_, i) => ({ key: `c${i}`, name: i === 0 ? "Code" : `Field ${i}`, width: 130, editable: i !== 0, frozen: i === 0 }));
export const makeRows = count => Array.from({ length: count }, (_, i) => ({ id: `row-${i}`, ...Object.fromEntries(columns.map((c, j) => [c.key, j === 0 ? `CODE-${String(i).padStart(5, "0")}` : `${i}.${j}`])) }));
