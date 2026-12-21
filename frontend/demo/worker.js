// Only static assets are fetched, before any user input is accepted.
async function start() {
  const base = new URL("./runtime/", self.location.href).href;
  importScripts(base + "pyodide.js");
  const [py, modules] = await Promise.all([
    loadPyodide({indexURL:base}),
    fetch(base + "kitchen-__VERSION__.json").then(r => r.json())
  ]);
  py.FS.mkdir("bakeslot");
  for (const [file, source] of Object.entries(modules)) py.FS.writeFile(file, source);
  const dispatch = py.runPython("from kitchen import dispatch\ndispatch");
  // No dynamic code generation from visitor input. JSON is passed as a value.
  self.onmessage = ({data}) => {
    try {
      const result = JSON.parse(dispatch(data.path, data.body));
      self.postMessage({...result,id:data.id});
    } catch {
      self.postMessage({id:data.id,status:400,data:{message:"Could not process this demo request. Check your order and retry."}});
    }
  };
  self.postMessage({ready:true});
}
start().catch(() => self.postMessage({ready:false}));
