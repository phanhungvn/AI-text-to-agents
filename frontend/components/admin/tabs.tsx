import type { ReactNode } from "react";

import {
  IconActivity,
  IconClock,
  IconGlobe,
  IconLayers,
  IconList,
  IconSettings,
  IconSpark,
  IconTag,
  IconTerminal,
  IconTicket,
  IconUsers,
} from "@/components/Icons";

export type TabKey =
  | "home"
  | "sessions"
  | "logs"
  | "audit"
  | "ai"
  | "models"
  | "chat"
  | "site"
  | "plans"
  | "coupons"
  | "users";

export type TabGroup = "Giám sát" | "Cấu hình" | "Kinh doanh" | "Tài khoản";

export interface TabMeta {
  key: TabKey;
  label: string;
  icon: ReactNode;
  title: string;
  subtitle: string;
  group: TabGroup;
}

export const GROUPS: TabGroup[] = ["Giám sát", "Cấu hình", "Kinh doanh", "Tài khoản"];

export const TABS: TabMeta[] = [
  {
    key: "home",
    label: "Trang chủ",
    icon: <IconActivity size={15} />,
    title: "Tổng quan hệ thống",
    subtitle: "Lưu lượng, tài nguyên và sức khoẻ dịch vụ trong 14 ngày gần nhất.",
    group: "Giám sát",
  },
  {
    key: "sessions",
    label: "Phiên làm việc",
    icon: <IconClock size={15} />,
    title: "Phiên làm việc",
    subtitle: "Mọi phiên đang mở, thời gian còn lại và thao tác đóng khẩn cấp.",
    group: "Giám sát",
  },
  {
    key: "logs",
    label: "Nhật ký hệ thống",
    icon: <IconTerminal size={15} />,
    title: "Nhật ký hệ thống",
    subtitle: "Dòng log của backend và worker theo thời gian thực, kèm tài nguyên máy chủ.",
    group: "Giám sát",
  },
  {
    key: "audit",
    label: "Kiểm toán",
    icon: <IconList size={15} />,
    title: "Nhật ký kiểm toán",
    subtitle: "Sự kiện bảo mật và thao tác quản trị, đọc từ cơ sở dữ liệu.",
    group: "Giám sát",
  },
  {
    key: "ai",
    label: "Cấu hình AI",
    icon: <IconSpark size={15} />,
    title: "Cấu hình AI",
    subtitle:
      "Đường dẫn API, model mặc định và khoá AI (khoá chỉ ghi, không bao giờ gửi về trình duyệt).",
    group: "Cấu hình",
  },
  {
    key: "models",
    label: "Model AI",
    icon: <IconLayers size={15} />,
    title: "Danh mục model AI",
    subtitle: "Thêm model qua API, đặt tên, chọn mức độ và chọn model mặc định cho cuộc trò chuyện.",
    group: "Cấu hình",
  },
  {
    key: "chat",
    label: "Cấu hình đoạn chat",
    icon: <IconSettings size={15} />,
    title: "Cấu hình đoạn chat",
    subtitle: "Giới hạn nền tảng: số đoạn chat đồng thời, sandbox, RAM, tuổi thọ phiên.",
    group: "Cấu hình",
  },
  {
    key: "site",
    label: "Cài đặt website",
    icon: <IconGlobe size={15} />,
    title: "Cài đặt website",
    subtitle: "Tiêu đề, thông báo khi mở web, chân trang và email hỗ trợ.",
    group: "Cấu hình",
  },
  {
    key: "plans",
    label: "Gói sử dụng",
    icon: <IconTag size={15} />,
    title: "Gói sử dụng",
    subtitle: "Gói ngày/tuần/tháng/năm, giá và giới hạn đi kèm từng gói.",
    group: "Kinh doanh",
  },
  {
    key: "coupons",
    label: "Mã giảm giá",
    icon: <IconTicket size={15} />,
    title: "Mã giảm giá",
    subtitle: "Giảm theo % hoặc số tiền, áp cho một gói hoặc mọi gói, có kiểm tra giá trước khi gửi.",
    group: "Kinh doanh",
  },
  {
    key: "users",
    label: "Người dùng",
    icon: <IconUsers size={15} />,
    title: "Người dùng",
    subtitle: "Tạo tài khoản, đổi quyền, đặt lại mật khẩu, gán gói và giới hạn riêng.",
    group: "Tài khoản",
  },
];
