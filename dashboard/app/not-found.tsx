import Link from "next/link";
export default function NotFound() {
  return <div><h1>찾을 수 없음</h1><p className="muted">이 tenant 에 없는 KPI·기간·레코드입니다.</p><Link href="/">Overview 로</Link></div>;
}
