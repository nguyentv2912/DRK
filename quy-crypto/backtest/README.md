# Backtest chiến lược quỹ crypto

Kiểm tra lại các chiến lược trong kế hoạch quỹ (Core + Alpha) trên dữ liệu thật của Binance.

| Chiến lược | File | Mô tả |
|---|---|---|
| Core | `strategies.core_hold` | BTC 60% / ETH 40%, tái cân bằng hằng ngày |
| Arbitrage funding | `strategies.funding_arbitrage` | Mua spot + bán khống perp cùng giá trị, thu funding. Chỉ vào lệnh khi funding trung bình 7 ngày > 0,01%/ngày |
| Trend-following | `strategies.trend_following` | 12 coin lớn, SMA 20/100, mục tiêu biến động 40%/năm, chỉ long |
| Quỹ | `strategies.combine` | 35% Core, 35% Arbitrage, 25% Trend, 5% tiền mặt, tái cân bằng hằng tháng |

## Chạy

```bash
pip install pandas numpy matplotlib pytest
python run_backtest.py                      # 2020-01-01 đến 2026-10-31
python run_backtest.py --start 2022-01-01   # đổi giai đoạn
python -m pytest -q tests                   # kiểm tra không nhìn trước tương lai
```

Lần chạy đầu tiên sẽ tải khoảng 2.000 file dữ liệu từ `data.binance.vision` và `data-api.binance.vision` vào `data_cache/` (mất 10–15 phút). Những lần sau đọc từ cache. Kết quả được lưu vào `ket_qua/`: `chi_so.csv`, `theo_nam.csv`, `equity.csv` và `equity.png`.

## Giả định và giới hạn

- Tín hiệu luôn dịch 1 ngày: quyết định dựa trên giá đóng cửa hôm qua, nắm giữ hôm nay.
- Phí: trend 0,1% trên giá trị giao dịch; arbitrage 0,06% mỗi lần vào hoặc ra cả hai chân. Có thể đổi bằng `--fee-trend` và `--fee-arb`.
- Danh sách coin là các coin lớn **hiện nay**, nên kết quả bị thiên lệch người sống sót (survivorship bias): các coin đã chết như LUNA hay FTT không có trong danh sách. Thực tế có thể kém hơn.
- Chưa tính: lãi trên tiền ký quỹ, rủi ro sàn sập, thanh lý khi giá biến động mạnh trong ngày, thuế.
- Backtest không phải thành tích thật. Không đưa con số này vào pitch deck như thành tích của quỹ.

## Phiên bản theo quyết định hội đồng (`run_council.py`)

```bash
python run_council.py   # kết quả lưu vào ket_qua_hoi_dong/
```

1. **Bộ lọc SMA200:** BTC dưới đường trung bình 200 ngày thì Core giảm từ 35% xuống 15% vốn.
2. **Ngân sách rủi ro:** Arbitrage cố định 40% vốn; Core và Trend chia 55% còn lại sao cho rủi ro hai bên bằng nhau (nghịch đảo biến động 90 ngày).
3. **Bỏ thiên lệch người sống sót:** mỗi đầu tháng chọn 12 coin có khối lượng 30 ngày lớn nhất từ 42 coin, gồm cả LUNA, FTT, WAVES, MATIC, EOS... Danh sách 42 coin vẫn do người chọn nên còn sót một phần thiên lệch.
4. **Kiểm tra ngoài mẫu:** tham số trend (20/50) và ngưỡng arbitrage được chọn trên 2020-2023, kiểm tra trên 2024-2026.
