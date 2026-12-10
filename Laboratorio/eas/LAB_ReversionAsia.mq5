//+------------------------------------------------------------------+
//| LAB_ReversionAsia.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en la sesion asiatica (poca volatilidad, rango lateral) los excesos
//| fuera de las bandas de Bollinger M15 vuelven a la media.
//|  - Entre InpHoraDesde e InpHoraHasta (servidor), cierre M15 fuera de BB(InpBbPeriodo,
//|    InpBbDesv) -> se opera en contra; objetivo la banda media (fijado al entrar);
//|    stop InpStopAtr x ATR M15 mas alla del cierre. Cierre forzado a InpCierre.
//|  - Una posicion a la vez; hasta InpMaxDia operaciones por noche.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: reversion en la sesion asiatica ---"
input int      InpBbPeriodo     = 20;
input double   InpBbDesv        = 2.0;
input double   InpStopAtr       = 1.5;
input int      InpHoraDesde     = 2;
input int      InpHoraHasta     = 8;
input int      InpCierre        = 9;
input int      InpMaxDia        = 2;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901601;

CTrade   trade;
int      hBb, hAtr;
datetime ultimaVela = 0;
int      dia = -1, opsHoy = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hBb  = iBands(_Symbol, PERIOD_CURRENT, InpBbPeriodo, 0, InpBbDesv, PRICE_CLOSE);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, 14);
   return (hBb == INVALID_HANDLE || hAtr == INVALID_HANDLE) ? INIT_FAILED : INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hBb); IndicatorRelease(hAtr); }

ulong MiPosicion()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return t;
     }
   return 0;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   MqlDateTime dt; TimeToStruct(t, dt);
   if(dt.day_of_year != dia) { dia = dt.day_of_year; opsHoy = 0; }

   ulong ticket = MiPosicion();
   if(ticket > 0) { if(dt.hour >= InpCierre) trade.PositionClose(ticket); return; }
   if(opsHoy >= InpMaxDia || dt.hour < InpHoraDesde || dt.hour >= InpHoraHasta) return;

   double sup[], med[], inf[], atr[];
   if(CopyBuffer(hBb, 1, 1, 1, sup) < 1 || CopyBuffer(hBb, 0, 1, 1, med) < 1 || CopyBuffer(hBb, 2, 1, 1, inf) < 1 ||
      CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(c1 < inf[0])
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(med[0] <= ask) return;
      if(trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), NormalizeDouble(med[0], dig), "LAB_ReversionAsia")) opsHoy++;
     }
   else if(c1 > sup[0])
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(med[0] >= bid) return;
      if(trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), NormalizeDouble(med[0], dig), "LAB_ReversionAsia")) opsHoy++;
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
