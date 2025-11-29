// frontend/src/App.tsx
import React, { useEffect, useState } from "react";

function App() {
  const [left, setLeft] = useState(0);
  const [right, setRight] = useState(0);
  const [ileft, setIleft] = useState("Smooth");
  const [iright, setIright] = useState("Smooth");

  useEffect(() => {
    const wsProto = (window.location.protocol === 'https:') ? 'wss' : 'ws';
    const wsUrl = `${wsProto}://${window.location.hostname}:8000/ws`;
    const ws = new WebSocket(wsUrl);
    ws.onopen = () => console.log('ws open');
    ws.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        if (data.vehicles_left !== undefined) setLeft(data.vehicles_left);
        if (data.vehicles_right !== undefined) setRight(data.vehicles_right);
        if (data.intensity_left) setIleft(data.intensity_left);
        if (data.intensity_right) setIright(data.intensity_right);
      } catch (e) { console.error('ws parse err', e); }
    };
    ws.onclose = () => console.log('ws closed');
    return () => ws.close();
  }, []);

  const videoSrc = `${window.location.protocol}//${window.location.hostname}:8000/video_feed`;

  return (
    <div style={{fontFamily: 'Arial, sans-serif', padding: 20}}>
      <h2>Smart Traffic — Live</h2>
      <div style={{display:'flex', gap:20}}>
        <div>
          <img src={videoSrc} alt="live" style={{width: 960, border: '1px solid #ddd'}} />
        </div>
        <div style={{width:300}}>
          <div style={{padding:10, background:'#222', color:'#fff', borderRadius:8, marginBottom:10}}>
            <h3 style={{margin:0}}>Left Lane</h3>
            <p style={{fontSize:28, margin:'6px 0'}}>{left}</p>
            <p>Intensity: <strong>{ileft}</strong></p>
          </div>
          <div style={{padding:10, background:'#222', color:'#fff', borderRadius:8}}>
            <h3 style={{margin:0}}>Right Lane</h3>
            <p style={{fontSize:28, margin:'6px 0'}}>{right}</p>
            <p>Intensity: <strong>{iright}</strong></p>
          </div>
        </div>
      </div>
    </div>
  );
}

export default App;
