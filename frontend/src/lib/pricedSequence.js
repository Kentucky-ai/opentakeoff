// Out-of-order priced estimates. The project page re-prices after every estimate edit, so two
// requests can be in flight and the OLDER one can land last — the bid totals then showed the
// numbers from before the latest edit. Each priced response is stamped with the order its request
// started in; the page applies a response only if nothing newer (a later response, or a reset to
// null/another value) was applied since that request began. Pure; pinned by
// scripts/test_priced_sequence.mjs.

export function pricedSequencer() {
  let started = 0, floor = 0;
  return {
    /** The client with pricedEstimate stamping its responses. */
    wrapApi(client) {
      const fetchPriced = client.pricedEstimate;
      if (typeof fetchPriced !== "function") return client;
      return {
        ...client,
        pricedEstimate: async (...args) => {
          const seq = ++started;
          const result = await fetchPriced(...args);
          if (result && typeof result === "object" && !Object.hasOwn(result, "_pricedSeq")) Object.defineProperty(result, "_pricedSeq", { value: seq });
          return result;
        },
      };
    },
    /** Should this value replace what is on screen? Anything unstamped (null, a value from
     *  elsewhere) always applies and makes every request already in flight stale. */
    accept(value) {
      const seq = value?._pricedSeq;
      if (seq == null) { floor = started; return true; }
      if (seq <= floor) return false;
      floor = seq;
      return true;
    },
  };
}
