"use client";
export default function Error({ error }: { error: Error }) {
  return <div><h1>데이터를 불러오지 못했습니다</h1><p className="muted">{error.message}</p>
    <p className="small">API 서버(RIE_API_URL)가 실행 중인지 확인하세요.</p></div>;
}
