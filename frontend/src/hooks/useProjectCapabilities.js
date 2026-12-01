import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { pollWhileVisible } from '../lib/visiblePoll.js';
import { useSuites } from '../lib/suites.js';

export default function useProjectCapabilities(projectId) {
  const companySuites = useSuites();
  const [state, setState] = useState({ id: null, view: null, error: '' });
  const generation = useRef(0);
  const refresh = useCallback(async () => {
    const request = ++generation.current;
    const view = await api.projectCapabilities(projectId);
    if (request === generation.current) setState({ id: projectId, view, error: '' });
    return view;
  }, [projectId]);
  useEffect(() => {
    let live = true;
    async function read() {
      const request = ++generation.current;
      try {
        const view = await api.projectCapabilities(projectId);
        if (live && request === generation.current) setState({ id: projectId, view, error: '' });
      } catch (error) {
        if (live && request === generation.current) setState({ id: projectId, view: null, error: error.message });
      }
    }
    read();
    const stop = pollWhileVisible(read, 15000);
    return () => { live = false; ++generation.current; stop(); };
  }, [projectId, companySuites]);
  return { capabilities: state.id === projectId ? state.view : null,
    error: state.id === projectId ? state.error : '', refresh };
}
