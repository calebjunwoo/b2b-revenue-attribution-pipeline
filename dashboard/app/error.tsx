"use client";
export default function Error({ error }: { error: Error }) {
  return <div><h1>Could not load the data</h1><p className="muted">{error.message}</p>
    <p className="small">Check that the API server (RIE_API_URL) is running.</p></div>;
}
