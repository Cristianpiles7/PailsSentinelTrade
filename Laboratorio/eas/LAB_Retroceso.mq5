//+------------------------------------------------------------------+
//| LAB_Retroceso.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en tendencia diaria, comprar el retroceso intradia a la media rapida
//| (y vender el rebote en tendencia bajista) da mejor entrada que la ruptura.
//|  - Tendencia: cierre D1 de ayer por encima/debajo de la EMA InpEmaD1 diaria.
//|  - Senal (H1): la vela cerrada toco la EMA InpEmaH1 horaria y cerro de nuevo a favor
//|    de la tendencia. Entrada entre InpHoraDesde e InpHoraHasta, una al dia.
//|  - Stop: InpStopAtr x ATR H1 mas alla del extremo de la vela senal; objetivo
//|    InpObjetivoR x riesgo; cierre forzado a InpCierre.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: retroceso a la media en tendencia ---"
input int      InpEmaD1         = 50;
input int      InpEmaH1         = 20;
input double   InpStopAtr       = 0.5;
input double   InpObjetivoR     = 2.0;
input int      InpHoraDesde     = 9;
input int      InpHoraHasta     = 20;
input int      InpCierre        = 22;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901501;

CTrade   trade;
int      hEmaD1, hEmaH1, hAtr;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hEmaD1 = iMA(_Symbol, PERIOD_D1, InpEmaD1, 0, MODE_EMA, PRICE_CLOSE);
   hEmaH1 = iMA(_Symbol, PERIOD_CURRENT, InpEmaH1, 0, MODE_EMA, PRICE_CLOSE);
   hAtr   = iATR(_Symbol, PERIOD_CURRENT, 14);
   if(hEmaD1 == INVALID_HANDLE || hEmaH1 == INVALID_HANDLE || hAtr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hEmaD1); IndicatorRelease(hEmaH1); IndicatorRelease(hAtr); }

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

   ulong ticket = MiPosicion();
   if(ticket > 0) { if(dt.hour >= InpCierre) trade.PositionClose(ticket); return; }
   if(diaOperado == dt.day_of_year || dt.hour < InpHoraDesde || dt.hour >= InpHoraHasta) return;

   double ed[], eh[], atr[];
   if(CopyBuffer(hEmaD1, 0, 1, 1, ed) < 1 || CopyBuffer(hEmaH1, 0, 1, 1, eh) < 1 || CopyBuffer(hAtr, 0, 1, 1, atr) < 1) return;
   double cD1 = iClose(_Symbol, PERIOD_D1, 1);
   double h1 = iHigh(_Symbol, PERIOD_CURRENT, 1), l1 = iLow(_Symbol, PERIOD_CURRENT, 1), c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool largo = cD1 > ed[0] && l1 <= eh[0] && c1 > eh[0];
   bool corto = cD1 < ed[0] && h1 >= eh[0] && c1 < eh[0];
   if(!largo && !corto) return;
   diaOperado = dt.day_of_year;

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double dist = ask - (l1 - InpStopAtr * atr[0]);
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(dist <= 0 || lotes <= 0) return;
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), NormalizeDouble(ask + InpObjetivoR * dist, dig), "LAB_Retroceso");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double dist = (h1 + InpStopAtr * atr[0]) - bid;
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(dist <= 0 || lotes <= 0) return;
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), NormalizeDouble(bid - InpObjetivoR * dist, dig), "LAB_Retroceso");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
