# Bot chạy thử (paper trading)

Bot mô phỏng quỹ Alpha Đa chiến lược bằng **giá thật của Binance** nhưng **không đặt lệnh thật**. Vốn giả định 500 triệu đồng, chạy đúng các quyết định của hội đồng cố vấn.

## Chạy

```bash
pip install pandas numpy
python run_bot.py chay                      # xử lý các ngày mới kể từ lần chạy trước
python run_bot.py chay-lui --tu 2026-06-01  # chạy lùi để xem bot hành xử trong quá khứ
python -m pytest -q tests                   # kiểm tra sổ sách và việc không dùng dữ liệu tương lai
```

Kết quả nằm trong `state/` (tài khoản chạy thử chính) hoặc `state_chay_lui/`:

- `bao_cao/moi_nhat.md`: báo cáo ngày mới nhất
- `nav.csv`: tài sản mỗi ngày, giá trị từng túi, trạng thái BTC so với đường 200 ngày
- `lenh.csv`: toàn bộ lệnh giả lập, kèm phí và lý do
- `trang_thai.json`: sổ sách để lần chạy sau tiếp tục

## Quy tắc bot đang chạy (sửa trong `config.json`)

| Túi | Tỷ trọng | Quy tắc |
|---|---|---|
| Arbitrage funding | 40% | BTC, ETH: mua spot + bán khống perp cùng giá trị khi funding trung bình 7 ngày > 0 |
| Core BTC/ETH | tối đa 35% (BTC trên đường 200 ngày) hoặc 15% (dưới) | 60/40, giải ngân dần 1/12 mỗi tháng, gấp đôi khi BTC < 52.500 USD |
| Trend-following | 55% trừ phần Core | 12 coin có khối lượng lớn nhất 30 ngày qua, mua khi SMA20 > SMA50 và giá > SMA50 |
| Dự phòng | 5% | Tiền mặt |

Core và Trend chia 55% theo rủi ro bằng nhau (nghịch đảo biến động 90 ngày). Vốn giữa các túi được chia lại đầu mỗi tháng và khi BTC cắt đường 200 ngày. Sụt giảm 10% từ đỉnh thì Core và Trend giảm một nửa; sụt giảm 20% thì dừng Core và Trend để rà soát.

## Giới hạn của mô phỏng

- Khớp lệnh tại giá đóng cửa ngày, phí spot 0,1% và perp 0,05%; chưa tính trượt giá khi thị trường mất thanh khoản.
- File dữ liệu hợp đồng của Binance trễ 1–2 ngày, nên bot luôn chậm 1–2 ngày so với hiện tại.
- Funding sau ngày cuối của file tháng là **số ước tính** từ chỉ số premium theo công thức của Binance. Ước tính đúng chiều nhưng có thể lệch từng ngày; báo cáo ghi rõ khi dùng số ước tính.
- Tỷ giá USDT/VND là giả định trong `config.json`.
- Không mô phỏng rủi ro sàn sập, thanh lý trong ngày hay lỗi API.
