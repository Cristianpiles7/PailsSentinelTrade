//+------------------------------------------------------------------+
//| LAB_KeltnerTendencia.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en divisas, los cierres fuera del canal de Keltner marcan el inicio
//| de tendencias que duran mas de lo que el mercado descuenta. Entra al primer
//| cierre fuera de la banda, protege con un stop de ATR que se arrastra
//| (chandelier) y sale cuando el cierre vuelve a la media central.
//| Seguimiento de tendencia clasico: pocas ganadoras grandes, muchas perdedoras pequenas.
//| Sin ancla horaria ni simbolo fijo: el mismo .ex5 se prueba en toda la cesta.
//| Sin PST_Control: solo para el Strategy Tester del Laboratorio.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura del canal de Keltner ---"
input int      InpEmaPeriod     = 20;    // media central del canal
input int      InpAtrPeriod     = 20;
input double   InpBandMult      = 2.0;   // anchura del canal en ATR
input group    "--- Riesgo y salida ---"
input double   InpStopMult      = 3.0;   // stop inicial y arrastrado (chandelier) en ATR
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900201;

CTrade   trade;
int      hEma, hAtr;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hEma = iMA(_Symbol, PERIOD_CURRENT, InpEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(hEma == INVALID_HANDLE || hAtr == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hEma); IndicatorRelease(hAtr); }

bool Leer(int h, double &v1, double &v2)  // v1 = vela 1 (recien cerrada), v2 = vela 2
  {
   double b[];
   ArraySetAsSeries(b, true);
   if(CopyBuffer(h, 0, 1, 2, b) < 2) return false;
   v1 = b[0]; v2 = b[1];
   return true;
  }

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

   double ema1, ema2, atr1, atr2;
   if(!Leer(hEma, ema1, ema2) || !Leer(hAtr, atr1, atr2) || atr1 <= 0) return;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1), c2 = iClose(_Symbol, PERIOD_CURRENT, 2);
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      long   tipo = PositionGetInteger(POSITION_TYPE);
      double sl   = PositionGetDouble(POSITION_SL);
      if((tipo == POSITION_TYPE_BUY && c1 < ema1) || (tipo == POSITION_TYPE_SELL && c1 > ema1))
        {
         trade.PositionClose(ticket);
         return;
        }
      // stop arrastrado: solo se mueve a favor
      double nuevo = tipo == POSITION_TYPE_BUY ? NormalizeDouble(c1 - InpStopMult * atr1, dig)
                                                : NormalizeDouble(c1 + InpStopMult * atr1, dig);
      if((tipo == POSITION_TYPE_BUY && nuevo > sl + pt) || (tipo == POSITION_TYPE_SELL && (sl == 0 || nuevo < sl - pt)))
         trade.PositionModify(ticket, nuevo, 0);
      return;
     }

   bool largo = c1 > ema1 + InpBandMult * atr1 && c2 <= ema2 + InpBandMult * atr2;
   bool corto = c1 < ema1 - InpBandMult * atr1 && c2 >= ema2 - InpBandMult * atr2;
   if(!largo && !corto) return;

   double dist  = InpStopMult * atr1;
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_KeltnerTendencia");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_KeltnerTendencia");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
