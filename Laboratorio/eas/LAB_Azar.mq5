//+------------------------------------------------------------------+
//| LAB_Azar.mq5 — EA de LABORATORIO: linea base de entradas al azar
//| No es una estrategia: sirve para calibrar el laboratorio. Entra cada vela con una
//| probabilidad P, en direccion al azar, con stop a K ATR y salida por tiempo a N velas.
//| Lo esperable es un PF algo por debajo de 1 (lo que se come el coste). Si una
//| estrategia da un PF muy por debajo de esta linea base, no es "mala suerte": el
//| mercado hizo sistematicamente lo contrario de lo que apostaba.
//| Semilla fija para que el resultado sea repetible.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input double   InpProbEntrada   = 0.10;  // probabilidad de entrar en cada vela sin posicion
input int      InpVelasMax      = 20;    // salida por tiempo
input int      InpAtrPeriod     = 20;
input double   InpStopMult      = 2.0;
input double   InpRiskPercent   = 0.5;
input int      InpSemilla       = 12345;
input long     InpMagic         = 900901;

CTrade   trade;
int      hAtr;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   MathSrand(InpSemilla);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   return hAtr == INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtr); }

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

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(iBarShift(_Symbol, PERIOD_CURRENT, (datetime)PositionGetInteger(POSITION_TIME)) >= InpVelasMax)
         trade.PositionClose(ticket);
      return;
     }
   if(MathRand() / 32767.0 >= InpProbEntrada) return;
   double atr[];
   if(CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   bool largo = MathRand() % 2 == 0;
   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopMult * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_Azar");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_Azar");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
