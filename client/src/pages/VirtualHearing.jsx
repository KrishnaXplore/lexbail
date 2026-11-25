import React, { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { useSelector } from "react-redux";
import toast from "react-hot-toast";
import Navbar from "../components/Navbar";

const ICE_SERVERS = {
  iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
};

const VirtualHearing = () => {
  const { roomId: paramRoomId } = useParams();
  const { token: reduxToken } = useSelector((state) => state.auth || {});
  const [roomId, setRoomId] = useState(paramRoomId || "hearing-101");
  const [joined, setJoined] = useState(false);
  const [muted, setMuted] = useState(false);
  const [videoOff, setVideoOff] = useState(false);
  const [statusText, setStatusText] = useState("Ready to join virtual bail hearing");

  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const wsRef = useRef(null);
  const pcRef = useRef(null);
  const localStreamRef = useRef(null);

  const getJwtToken = () => {
    if (reduxToken) return reduxToken;
    const raw = localStorage.getItem("token");
    if (!raw) return "";
    try {
      return JSON.parse(raw);
    } catch {
      return raw;
    }
  };

  const cleanupCall = () => {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    if (pcRef.current) {
      pcRef.current.close();
      pcRef.current = null;
    }
    if (localStreamRef.current) {
      localStreamRef.current.getTracks().forEach((track) => track.stop());
      localStreamRef.current = null;
    }
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    setJoined(false);
    setStatusText("Disconnected from hearing room");
  };

  useEffect(() => {
    return () => cleanupCall();
  }, []);

  const createPeerConnection = (ws, stream) => {
    const pc = new RTCPeerConnection(ICE_SERVERS);

    stream.getTracks().forEach((track) => pc.addTrack(track, stream));

    pc.ontrack = (event) => {
      if (remoteVideoRef.current && event.streams[0]) {
        remoteVideoRef.current.srcObject = event.streams[0];
        setStatusText("Connected with remote participant");
      }
    };

    pc.onicecandidate = (event) => {
      if (event.candidate && ws.readyState === WebSocket.OPEN) {
        ws.send(
          JSON.stringify({
            type: "ice-candidate",
            candidate: event.candidate,
          })
        );
      }
    };

    pcRef.current = pc;
    return pc;
  };

  const joinHearing = async () => {
    const jwtToken = getJwtToken();
    if (!jwtToken) {
      toast.error("JWT token missing. Please log in again.");
      return;
    }
    if (!roomId.trim()) {
      toast.error("Enter a valid hearing room ID or application number.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: true,
        audio: true,
      });
      localStreamRef.current = stream;
      if (localVideoRef.current) {
        localVideoRef.current.srcObject = stream;
      }

      const wsUrl = `ws://localhost:5001/ws/hearing/${encodeURIComponent(
        roomId.trim()
      )}?token=${encodeURIComponent(jwtToken)}`;
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      const pc = createPeerConnection(ws, stream);

      ws.onopen = () => {
        setJoined(true);
        setStatusText(`Joined room "${roomId.trim()}" — waiting for peer...`);
        toast.success("Joined virtual bail hearing");
      };

      ws.onmessage = async (event) => {
        const data = JSON.parse(event.data);

        if (data.type === "peer-joined") {
          setStatusText("Participant joined — negotiating secure WebRTC stream...");
          const offer = await pc.createOffer();
          await pc.setLocalDescription(offer);
          ws.send(JSON.stringify({ type: "offer", sdp: offer }));
        } else if (data.type === "offer") {
          await pc.setRemoteDescription(new RTCSessionDescription(data.sdp));
          const answer = await pc.createAnswer();
          await pc.setLocalDescription(answer);
          ws.send(JSON.stringify({ type: "answer", sdp: answer }));
        } else if (data.type === "answer") {
          await pc.setRemoteDescription(new RTCSessionDescription(data.sdp));
        } else if (data.type === "ice-candidate" && data.candidate) {
          await pc.addIceCandidate(new RTCIceCandidate(data.candidate));
        } else if (data.type === "peer-left") {
          if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
          setStatusText("Remote participant left the hearing");
        }
      };

      ws.onerror = () => {
        toast.error("WebSocket signaling error");
        cleanupCall();
      };

      ws.onclose = (e) => {
        if (e.code === 1008) {
          toast.error("Authentication failed for virtual hearing");
        }
        setJoined(false);
      };
    } catch (err) {
      console.error("Failed to start virtual hearing:", err);
      toast.error("Could not access camera/microphone or connect");
      cleanupCall();
    }
  };

  const toggleMute = () => {
    if (!localStreamRef.current) return;
    localStreamRef.current.getAudioTracks().forEach((t) => {
      t.enabled = !t.enabled;
    });
    setMuted((prev) => !prev);
  };

  const toggleVideo = () => {
    if (!localStreamRef.current) return;
    localStreamRef.current.getVideoTracks().forEach((t) => {
      t.enabled = !t.enabled;
    });
    setVideoOff((prev) => !prev);
  };

  return (
    <div className="min-h-screen bg-slategray text-white">
      <Navbar />
      <div className="max-w-5xl mx-auto px-6 py-8">
        <h1 className="text-3xl font-bold mb-2">Virtual Bail Hearing (WebRTC)</h1>
        <p className="text-sm text-gray-300 mb-6">{statusText}</p>

        <div className="flex flex-wrap gap-3 mb-6 items-center">
          <input
            type="text"
            value={roomId}
            disabled={joined}
            onChange={(e) => setRoomId(e.target.value)}
            placeholder="Application No / Room ID"
            className="px-4 py-2 rounded text-black bg-white w-64"
          />
          {!joined ? (
            <button
              onClick={joinHearing}
              className="px-5 py-2 rounded bg-green-600 hover:bg-green-700 font-semibold"
            >
              Join Hearing
            </button>
          ) : (
            <>
              <button
                onClick={toggleMute}
                className="px-4 py-2 rounded bg-yellow-600 hover:bg-yellow-700 font-semibold"
              >
                {muted ? "Unmute" : "Mute"}
              </button>
              <button
                onClick={toggleVideo}
                className="px-4 py-2 rounded bg-blue-600 hover:bg-blue-700 font-semibold"
              >
                {videoOff ? "Turn Camera On" : "Turn Camera Off"}
              </button>
              <button
                onClick={cleanupCall}
                className="px-5 py-2 rounded bg-red-600 hover:bg-red-700 font-semibold"
              >
                Leave Hearing
              </button>
            </>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="bg-black/60 rounded-lg p-3">
            <p className="text-xs uppercase tracking-wide text-gray-300 mb-2">
              Local Video (You)
            </p>
            <video
              ref={localVideoRef}
              autoPlay
              muted
              playsInline
              className="w-full h-72 object-cover rounded bg-black"
            />
          </div>
          <div className="bg-black/60 rounded-lg p-3">
            <p className="text-xs uppercase tracking-wide text-gray-300 mb-2">
              Remote Participant (Judge / Counsel)
            </p>
            <video
              ref={remoteVideoRef}
              autoPlay
              playsInline
              className="w-full h-72 object-cover rounded bg-black"
            />
          </div>
        </div>
      </div>
    </div>
  );
};

export default VirtualHearing;
