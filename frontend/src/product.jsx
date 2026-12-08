// Which product and tenant this server is (backend/product.py). Read once, before sign-in,
// so the sign-in page is branded with the customer company too. A failed read falls back
// to the plain product name — never another brand.
import { createContext, useContext, useEffect, useState } from "react";
import { api } from "./api.js";
import { setSuites } from "./lib/suites.js";
import { tx } from "./i18n/index.js";

const FALLBACK = { product: "opentakeoff", name: "OpenTakeoff", assistant: "Assistant", tenant: "", login: "email", terms_url: "/terms" };
const ProductCtx = createContext(FALLBACK);
export const useProduct = () => useContext(ProductCtx);

export function ProductProvider({ children }) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    api.product().then((p) => { setSuites(p.suites); setInfo({ ...FALLBACK, ...p, assistant: tx(p.assistant || FALLBACK.assistant) }); }).catch(() => setInfo(FALLBACK));
  }, []);
  useEffect(() => {
    if (info) document.title = info.tenant ? tx("{{tenant}} · OpenTakeoff", { tenant: info.tenant }) : "OpenTakeoff";
  }, [info]);
  if (!info) return null;   // one tiny public request; never flash the wrong brand
  return <ProductCtx.Provider value={info}>{children}</ProductCtx.Provider>;
}
