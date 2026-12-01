// Remote workspace configuration controls MCP proposals and rollback too.
export async function workspaceReadingModes(apiRaw) {
  const off={rooms:'off',linear:'off',symbol_legend:'off'};
  try {
    const response=await apiRaw('GET','/api/reading/health',{timeout:10000});
    const modes=response.data?.modes;
    if(!response.ok||!modes)throw new Error('health unavailable');
    if(Object.keys(off).some(key=>!['off','shadow','on'].includes(modes[key])))throw new Error('invalid modes');
    return {modes:Object.fromEntries(Object.keys(off).map(key=>[key,modes[key]])),status:'read',source:'backend_health'};
  } catch {
    return {modes:off,status:'unavailable',source:'backend_health',reason:'workspace_modes_unavailable'};
  }
}
