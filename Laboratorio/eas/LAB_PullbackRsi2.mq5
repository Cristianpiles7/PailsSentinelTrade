//+------------------------------------------------------------------+
//| LAB_PullbackRsi2.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en divisas, los retrocesos cortos dentro de una tendencia de fondo
//| se recuperan. Compra cuando el precio esta sobre la EMA de tendencia y el RSI
//| de periodo corto marca sobreventa extrema; venta simetrica. Sale cuando el
//| cierre vuelve sobre la media corta, o por tiempo, o por stop de ATR.
//| Muchas operaciones por par -> el walk-forward tiene muestra suficiente.
//| Sin ancla horaria ni simbolo fijo: el mismo .ex5 se prueba en toda la cesta.
//| Sin PST_Control: solo para el Strategy Tester del Laboratorio.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: retroceso con RSI corto a favor de tendencia ---"
input int      InpTrendEma      = 200;   // EMA de tendencia de fondo
input int      InpRsiPeriod     = 2;
input double   InpRsiEntry      = 10.0;  // largo si RSI < esto; corto si RSI > 100 - esto
input int      InpExitSma       = 5;     // sale cuando el cierre cruza esta media a favor
input int      InpMaxBars       = 10;    // salida por tiempo (velas)
input group    "--- Riesgo ---"
input int      InpAtrPeriod     = 14;
input double   InpAtrStopMult   = 2.5;   // stop de proteccion
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900101;

CTrade   trade;
int      hEma, hRsi, hSma, hAtr;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hEma = iMA(_Symbol, PERIOD_CURRENT, InpTrendEma, 0, MODE_EMA, PRICE_CLOSE);
   hRsi = iRSI(_Symbol, PERIOD_CURRENT, InpRsiPeriod, PRICE_CLOSE);
   hSma = iMA(_Symbol, PERIOD_CURRENT, InpExitSma, 0, MODE_SMA, PRICE_CLOSE);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(hEma == INVALID_HANDLE || hRsi == INVALID_HANDLE || hSma == INVALID_HANDLE || hAtr == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   IndicatorRelease(hEma); IndicatorRelease(hRsi); IndicatorRelease(hSma); IndicatorRelease(hAtr);
  }

double Valor(int h, int shift = 1)
  {
   double b[];
   if(CopyBuffer(h, 0, shift, 1, b) < 1) return EMPTY_VALUE;
   return b[0];
  }

// Devuelve el ticket de la posicion propia (0 si no hay)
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

   double cierre = iClose(_Symbol, PERIOD_CURRENT, 1);
   double ema = Valor(hEma), rsi = Valor(hRsi), sma = Valor(hSma), atr = Valor(hAtr);
   if(ema == EMPTY_VALUE || rsi == EMPTY_VALUE || sma == EMPTY_VALUE || atr == EMPTY_VALUE || atr <= 0) return;

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      long tipo = PositionGetInteger(POSITION_TYPE);
      int velas = iBarShift(_Symbol, PERIOD_CURRENT, (datetime)PositionGetInteger(POSITION_TIME));
      bool salir = velas >= InpMaxBars
                   || (tipo == POSITION_TYPE_BUY && cierre > sma)
                   || (tipo == POSITION_TYPE_SELL && cierre < sma);
      if(salir) trade.PositionClose(ticket);
      return;
     }

   bool largo = cierre > ema && rsi < InpRsiEntry;
   bool corto = cierre < ema && rsi > 100.0 - InpRsiEntry;
   if(!largo && !corto) return;

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpAtrStopMult * atr;
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_PullbackRsi2");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_PullbackRsi2");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
